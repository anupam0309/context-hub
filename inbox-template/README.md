# hub-inbox

Notes that chat apps save through the hub connector. They wait here until a laptop agent files them into the hub.

- The connector can write only to this repo. It can never change the hub.
- A laptop agent files each note after a privacy scan, then deletes it here.
- Every push here is scanned for secrets in CI.

Made from the context-hub inbox template.
