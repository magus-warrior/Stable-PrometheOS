# SSL Troubleshooting

## Browser error: `net::ERR_SSL_PROTOCOL_ERROR` on `https://<host>:5001`

If HomeAuto is loaded over HTTPS and the frontend tries to call the audio API at
`https://<host>:5001` while the audio service is still HTTP-only, browsers fail
the TLS handshake and show errors like:

- `GET https://<host>:5001/tracks net::ERR_SSL_PROTOCOL_ERROR`
- `TypeError: Failed to fetch`
- `Failed to reach audio service ... audio service on port 5001 is still HTTP-only`

### Why this happens

The page is secure (`https://...`) and the audio endpoint is also requested as
HTTPS. If port `5001` is not configured with TLS certificates, the browser
cannot establish an SSL/TLS session and blocks the request.

### Fix options

1. **Preferred: proxy audio through the same HTTPS origin**
   - Route `/audio/*` (or similar) through HomeAuto/nginx to `http://127.0.0.1:5001`.
   - Keep browser traffic HTTPS while backend hop stays local HTTP.

2. **Enable TLS directly on the audio service**
   - Configure certificates and serve the audio API as HTTPS on `:5001`.

3. **Use a valid HTTPS override via `AUDIO_BASE_URL`**
   - Set `AUDIO_BASE_URL` to an endpoint that is actually serving HTTPS.
   - Example: `https://homeauto.example.com/audio`.

### Quick checks

- Verify what the frontend is using as base URL (settings/env `AUDIO_BASE_URL`).
- Open the endpoint directly in a browser:
  - `https://<host>:5001/status`
  - If this fails with SSL/protocol/certificate errors, TLS is not correctly configured on `:5001`.
- If nginx is handling TLS, ensure the proxy target for audio is configured and reachable.
