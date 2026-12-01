import sys


class CredentialStorageUnavailable(RuntimeError):
    pass


def save_credential(device_id, credential):
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes

        crypt32 = ctypes.WinDLL("Crypt32.dll")
        crypt32.CryptProtectData.argtypes = [
            ctypes.POINTER(ctypes.c_ubyte),
            wintypes.LPCWSTR,
            ctypes.c_void_p,
            ctypes.c_void_p,
            ctypes.c_void_p,
            wintypes.DWORD,
            ctypes.POINTER(ctypes.c_ubyte),
        ]
        # Use DPAPI through Windows Credential Manager-compatible data protection
        # by storing only an OS-protected blob.
        import base64
        blob = (credential + "\n" + device_id).encode("utf-8")
        import ctypes as c
        source = c.create_string_buffer(blob)
        class DATA_BLOB(c.Structure):
            _fields_ = [("cbData", c.DWORD), ("pbData", c.POINTER(c.c_ubyte))]
        data = DATA_BLOB(len(blob), c.cast(source, c.POINTER(c.c_ubyte)))
        out = DATA_BLOB()
        if not crypt32.CryptProtectData(c.byref(data), "Sentinel Trace Collector", None, None, None, 0, c.byref(out)):
            raise CredentialStorageUnavailable("Windows DPAPI rejected credential storage.")
        protected = c.string_at(out.pbData, out.cbData)
        crypt32.LocalFree(out.pbData)
        return base64.b64encode(protected).decode("ascii")
    try:
        import keyring
        keyring.set_password("SENTINEL TRACE Collector", "device-credential", credential)
        keyring.set_password("SENTINEL TRACE Collector", "device-id", device_id)
        return "keyring"
    except Exception as exc:
        raise CredentialStorageUnavailable(
            "No supported OS-protected credential store is available."
        ) from exc


def load_credential(protected):
    if sys.platform == "win32":
        import base64
        import ctypes
        crypt32 = ctypes.WinDLL("Crypt32.dll")
        crypt32.CryptUnprotectData.argtypes = [
            ctypes.POINTER(ctypes.c_ubyte),
            ctypes.POINTER(ctypes.c_wchar_p),
            ctypes.c_void_p,
            ctypes.c_void_p,
            ctypes.c_void_p,
            ctypes.wintypes.DWORD,
            ctypes.POINTER(ctypes.c_ubyte),
        ]
        raw = base64.b64decode(protected)
        source = ctypes.create_string_buffer(raw)
        class DATA_BLOB(ctypes.Structure):
            _fields_ = [("cbData", ctypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_ubyte))]
        data = DATA_BLOB(len(raw), ctypes.cast(source, ctypes.POINTER(ctypes.c_ubyte)))
        out = DATA_BLOB()
        if not crypt32.CryptUnprotectData(ctypes.byref(data), None, None, None, None, 0, ctypes.byref(out)):
            raise CredentialStorageUnavailable("Windows DPAPI could not unlock the credential.")
        blob = ctypes.string_at(out.pbData, out.cbData)
        ctypes.windll.kernel32.LocalFree(out.pbData)
        credential, _, device_id = blob.decode("utf-8").partition("\n")
        return device_id, credential
    import keyring
    return (
        keyring.get_password("SENTINEL TRACE Collector", "device-id"),
        keyring.get_password("SENTINEL TRACE Collector", "device-credential"),
    )
