# Test certificate

`localhost.crt.pem` and `localhost.key.pem` are a self-signed certificate for
`localhost` / `127.0.0.1`, used only by `tests/test_e2e.py` to run a local HTTPS
server and verify the HTTPS HLS detection/download flow.

They are test fixtures, not production credentials. Do not reuse them elsewhere.
