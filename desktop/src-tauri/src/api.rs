//! HTTP client for the Context OS API. The bearer token is read from the OS credential store
//! for each request and is never returned to the webview.

use serde::Deserialize;
use serde_json::Value;

const SERVICE: &str = "Context OS desktop";

fn entry(base_url: &str) -> Result<keyring::Entry, String> {
    keyring::Entry::new(SERVICE, base_url).map_err(|err| format!("Credential store unavailable: {err}"))
}

pub fn has_token(base_url: &str) -> bool {
    entry(base_url).and_then(|e| e.get_password().map_err(|err| err.to_string())).is_ok()
}

fn token(base_url: &str) -> Result<String, String> {
    entry(base_url)?.get_password().map_err(|_| "This device is not paired. Pair it from Settings → Access tokens.".to_string())
}

pub fn forget_token(base_url: &str) -> Result<(), String> {
    match entry(base_url)?.delete_credential() {
        Ok(()) | Err(keyring::Error::NoEntry) => Ok(()),
        Err(err) => Err(err.to_string()),
    }
}

pub struct Paired {
    pub email: String,
    pub device_name: String,
}

#[derive(Deserialize)]
struct Envelope {
    data: Option<Value>,
    detail: Option<Value>,
}

pub struct Client {
    http: reqwest::Client,
}

impl Client {
    pub fn new() -> Self {
        let http = reqwest::Client::builder()
            .timeout(std::time::Duration::from_secs(20))
            .redirect(reqwest::redirect::Policy::none())
            .build()
            .expect("HTTP client");
        Self { http }
    }

    async fn read(response: reqwest::Response) -> Result<Value, String> {
        let status = response.status();
        let body: Envelope = response.json().await.map_err(|_| format!("Unexpected response from the server ({status})"))?;
        if status.is_success() {
            return Ok(body.data.unwrap_or(Value::Null));
        }
        let detail = body.detail.map(|value| match value {
            Value::String(text) => text,
            Value::Object(map) => map.get("message").and_then(Value::as_str).unwrap_or("Request refused").to_string(),
            other => other.to_string(),
        });
        Err(match status.as_u16() {
            401 => "Not connected: this device's access was revoked or has expired. Pair it again.".into(),
            403 => detail.unwrap_or_else(|| "This device is not allowed to do that.".into()),
            _ => detail.unwrap_or_else(|| format!("Request failed ({status})")),
        })
    }

    fn failure(err: reqwest::Error) -> String {
        if err.is_connect() || err.is_timeout() { "Cannot reach the Context OS server.".into() } else { "Network request failed.".into() }
    }

    pub async fn get(&self, base: &str, path: &str) -> Result<Value, String> {
        let response = self.http.get(format!("{base}{path}")).bearer_auth(token(base)?).send().await.map_err(Self::failure)?;
        Self::read(response).await
    }

    pub async fn post(&self, base: &str, path: &str, body: &Value) -> Result<Value, String> {
        let response = self.http.post(format!("{base}{path}")).bearer_auth(token(base)?).json(body).send().await.map_err(Self::failure)?;
        Self::read(response).await
    }

    /// Exchange a one-use pairing code; the returned secret goes straight into the credential store.
    pub async fn pair(&self, base: &str, code: &str, device_name: &str) -> Result<Paired, String> {
        let body = serde_json::json!({ "code": code, "device_name": device_name });
        let response = self.http.post(format!("{base}/v1/desktop/pair")).json(&body).send().await.map_err(Self::failure)?;
        let data = Self::read(response).await?;
        let secret = data.get("token").and_then(Value::as_str).ok_or("Pairing response had no token")?;
        entry(base)?.set_password(secret).map_err(|err| format!("Could not save the credential: {err}"))?;
        Ok(Paired {
            email: data.get("email").and_then(Value::as_str).unwrap_or_default().to_string(),
            device_name: data.get("name").and_then(Value::as_str).unwrap_or(device_name).to_string(),
        })
    }
}
