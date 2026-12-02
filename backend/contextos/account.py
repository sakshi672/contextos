"""Permanent account deletion (vision §52, §54): everything the account owns, including original files."""

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field

from .auth import COOKIE, cookie_secure, verify_password, write_session
from .database import connection
from .object_cleanup import cleanup_one

router = APIRouter(prefix="/v1/account", tags=["account"])
CONFIRMATION = "DELETE MY ACCOUNT"


class DeleteAccount(BaseModel):
    password: str = Field(min_length=1, max_length=1024)
    confirmation: str = Field(max_length=100)


@router.post("/delete")
def delete_account(payload: DeleteAccount, response: Response, session: dict = Depends(write_session)) -> dict:
    """Requires the password and the typed phrase. Database rows cascade from the account; original
    files are queued in object_deletions first and removed right away (failures keep retrying)."""
    if payload.confirmation.strip() != CONFIRMATION:
        raise HTTPException(422, detail=f"Type {CONFIRMATION} to confirm")
    account_id = session["account_id"]
    with connection() as db:
        account = db.execute("SELECT password_hash FROM accounts WHERE id = %s FOR UPDATE", (account_id,)).fetchone()
        if account is None or not verify_password(payload.password, account["password_hash"]):
            raise HTTPException(403, detail="Password is incorrect")
        keys = [row["object_key"] for row in db.execute(
            "SELECT object_key FROM memory_assets WHERE account_id = %s AND storage_state <> 'deleted'", (account_id,))]
        for key in keys:
            db.execute("""INSERT INTO object_deletions (id, account_id, object_key) VALUES (gen_random_uuid(), %s, %s)
                ON CONFLICT (object_key) DO NOTHING""", (account_id, key))
        counts = db.execute("""SELECT (SELECT count(*) FROM memories WHERE account_id = %s) AS memories,
            (SELECT count(*) FROM memory_assets WHERE account_id = %s) AS files""", (account_id, account_id)).fetchone()
        db.execute("DELETE FROM accounts WHERE id = %s", (account_id,))
    removed = 0
    while cleanup_one(account_id=account_id):
        removed += 1
        if removed > len(keys) + 5:
            break
    with connection() as db:
        pending = db.execute("SELECT count(*) AS n FROM object_deletions WHERE account_id = %s", (account_id,)).fetchone()["n"]
    response.delete_cookie(COOKIE, path="/", secure=cookie_secure(), samesite="lax")
    return {"data": {"deleted": True, "memories": counts["memories"], "files": counts["files"],
                     "files_pending_removal": pending}, "error": None}
