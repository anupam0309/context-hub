# Neutral forms

Replace an identifier with something that keeps the meaning and loses the identity.

| Instead of | Write |
| --- | --- |
| Client, org or project name | A role: `the client`, `the source system`, `<ENTRY_APP>`; in fixtures `sample-org`, `orders-sapi` |
| A real app or flow name | Its role: `the billing process API`, `the sync flow`, `<DEPENDENCY_APP>` |
| A person or user name | The role: `the integration user`, `the operator`, `a teammate` |
| A real email | `user@example.com`, `ops@sample.invalid` |
| A tenant host | `https://<my-domain>.my.salesforce.com`, `orders-sapi.example.invalid` |
| An org, environment or record ID | A placeholder (`<ORG_ID>`) or an obviously synthetic value |
| A home path | `<repo>/...` or `~/...` |
| "observed on <client>'s dev app" | "observed on a non-production app over two days on connector 11.x" |
| A measurement in a client sandbox | "measured on a CloudHub 2.0 shared-region sandbox, runtime 4.9, Java 17, on <date>" |

Keep the facts that make evidence useful (platform, versions, settings, dates, numbers) and drop
the ones that identify (org, environment, app, host, user).

## When it is already out

1. Stop. Do not push more on top.
2. Tell the user what leaked and where, by file, commit or release and term index.
3. A secret: rotate it first; history cleanup does not undo exposure.
4. An identifier: the user decides between a follow-up commit that removes it, rewriting
   unpublished history, or for a release or package, deprecating or unpublishing that version.
   Force-push, release deletion and unpublishing happen only on the user's explicit instruction.
