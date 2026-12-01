import sys


class CredentialStorageUnavailable(RuntimeError):
    pass


def save_credential(device_id, credential):
    if sys.platform == "win32":
        import base64
        import ctypes
        from ctypes import wintypes

        class DATA_BLOB(ctypes.Structure):
            _fields_ = [
                ("cbData", wintypes.DWORD),
                ("pbData", ctypes.POINTER(ctypes.c_ubyte)),
            ]

        crypt32 = ctypes.WinDLL("Crypt32.dll")
        crypt32.CryptProtectData.argtypes = [
            ctypes.POINTER(DATA_BLOB),
            wintypes.LPCWSTR,
            ctypes.c_void_p,
            ctypes.c_void_p,
            ctypes.c_void_p,
            wintypes.DWORD,
            ctypes.POINTER(DATA_BLOB),
        ]
        crypt32.CryptProtectData.restype = wintypes.BOOL
        blob = (credential + "\n" + device_id).encode("utf-8")
        source = ctypes.create_string_buffer(blob)
        data = DATA_BLOB(
            len(blob), ctypes.cast(source, ctypes.POINTER(ctypes.c_ubyte)),
        )
        out = DATA_BLOB()
        if not crypt32.CryptProtectData(
            ctypes.byref(data), "Sentinel Trace Collector",
            None, None, None, 0, ctypes.byref(out),
        ):
            raise CredentialStorageUnavailable("Windows DPAPI rejected credential storage.")
        protected = ctypes.string_at(out.pbData, out.cbData)
        kernel32 = ctypes.WinDLL("Kernel32.dll")
        kernel32.LocalFree.argtypes = [ctypes.c_void_p]
        kernel32.LocalFree.restype = ctypes.c_void_p
        kernel32.LocalFree(out.pbData)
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
        from ctypes import wintypes

        class DATA_BLOB(ctypes.Structure):
            _fields_ = [
                ("cbData", wintypes.DWORD),
                ("pbData", ctypes.POINTER(ctypes.c_ubyte)),
            ]

        crypt32 = ctypes.WinDLL("Crypt32.dll")
        crypt32.CryptUnprotectData.argtypes = [
            ctypes.POINTER(DATA_BLOB),
            ctypes.POINTER(ctypes.c_wchar_p),
            ctypes.c_void_p,
            ctypes.c_void_p,
            ctypes.c_void_p,
            wintypes.DWORD,
            ctypes.POINTER(DATA_BLOB),
        ]
        crypt32.CryptUnprotectData.restype = wintypes.BOOL
        raw = base64.b64decode(protected)
        source = ctypes.create_string_buffer(raw)
        data = DATA_BLOB(
            len(raw), ctypes.cast(source, ctypes.POINTER(ctypes.c_ubyte)),
        )
        out = DATA_BLOB()
        if not crypt32.CryptUnprotectData(
            ctypes.byref(data), None, None, None, None, 0, ctypes.byref(out),
        ):
            raise CredentialStorageUnavailable("Windows DPAPI could not unlock the credential.")
        blob = ctypes.string_at(out.pbData, out.cbData)
        kernel32 = ctypes.WinDLL("Kernel32.dll")
        kernel32.LocalFree.argtypes = [ctypes.c_void_p]
        kernel32.LocalFree.restype = ctypes.c_void_p
        kernel32.LocalFree(out.pbData)
        credential, _, device_id = blob.decode("utf-8").partition("\n")
        return device_id, credential
    import keyring
    return (
        keyring.get_password("SENTINEL TRACE Collector", "device-id"),
        keyring.get_password("SENTINEL TRACE Collector", "device-credential"),
    )
