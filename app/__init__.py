"""ClaimLens: multimodal claims investigation workspace (lean hackathon build)."""
import os

# Many company networks inspect HTTPS with their own certificate, which Python does not trust by default.
# truststore makes Python use the operating system's certificate store instead. Set USE_SYSTEM_CERTS=0 to turn it off.
if os.getenv("USE_SYSTEM_CERTS", "1") != "0":
    try:
        import truststore

        truststore.inject_into_ssl()
    except Exception:  # not installed, or an old Python: fall back to the bundled certificates
        pass
