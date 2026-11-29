Public test credentials for the loopback-only Windows TLS fixture.

The server private key is intentionally public and must never secure a service.
The CA signing key was discarded. The CA and localhost certificate expire in
November 2027; renew these test fixtures before then. The proof trusts the CA
only in the disposable runner LocalMachine store and removes it in a finally block.
No production or account trust stores are modified.
