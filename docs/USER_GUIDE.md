# Using Context OS

Context OS is currently a local development product. The web app and browser extension save into the same signed-in account. The default interface is light, and cloud AI starts off.

## Save something

Use the sidebar's **Save** actions for a link, webpage, note, pasted text, image, PDF, DOCX, or text file. **Save a link** keeps the address and details you enter. **Save webpage** tries to fetch readable text from a public page; if the site blocks access, the URL and your note remain saved. Uploaded files retain the original and gain searchable text after processing. Open a memory to check its extraction status and original source.

For browser capture, connect the extension from the web app using **Connect extension** and its one-time code. Click the extension on a tab to save it. The confirmation panel lets you add a note or project and, separately, save a screenshot of the *visible tab area*. If the tab restricts text access, the extension explains what it could save. Check the saved item in the web library.

## Find and organize memories

Open **Search** and enter a title, source, phrase, or partial recollection. Narrow results with type, source, date, project, tag, or collection filters. Match labels explain why an item appeared. When Intelligent Memory is enabled, semantic results and approximate date, source, or file-type hints may help rank results; these hints do not exclude other items. Open the original memory to verify it.

Use **Projects & organization** to group memories in several projects, collections, or tags without making copies. **Timeline** shows when items were saved. **Connections** offers a graph and a list; the list contains relationship explanations and edit or remove controls. Highlights and annotations live in each memory's detail view and may be marked stale if the underlying text changes.

## Export, import, and delete

Choose **Export your data** to download an account ZIP. It includes memories, available original files, saved text, projects, collections, tags, relationships, and annotations. Keep the ZIP private: it contains your saved content. Choose **Import data** to restore a Context OS ZIP or import browser-bookmark HTML. The result reports imported items, duplicates, failures, restored relationships and annotations, and any context that could not be matched to saved text. Importing the same ZIP again does not duplicate matching relationships or annotations.

Open a memory and choose its **Delete** action to remove it and its attached content, annotations, and connections. Export first if you want a copy. Deleting a memory from the account does not delete the original webpage on the internet.

## Intelligent Memory and privacy

Open **Intelligent Memory** from the sidebar. Cloud AI is optional and off by default. A server operator must configure a provider key before you can enable it. Read the processing disclosure, choose a monthly token limit, and explicitly agree before enabling. The app shows token use; the limit is not a currency guarantee. You can disable AI while keeping capture, keyword search, projects, and manual connections. When disabling it, you can also choose to remove generated embeddings, suggestions, and answers.

Assistant answers cite saved sources and distinguish source facts from model inferences and missing evidence. Open citations to check them. Relationship and named-entity proposals require approval before they are added; approved connections can be removed in **Connections**, and approved entity assignments can be removed from the memory panel. AI quality has not yet been validated with a live provider key.
