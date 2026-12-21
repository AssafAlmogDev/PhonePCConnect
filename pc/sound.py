"""What the PC plays (WASAPI loopback) as 48 kHz stereo 16-bit samples, sent as they are: small next to the video, no delay."""
import ctypes
import threading
import time
from ctypes import POINTER, c_int64, c_uint64, c_ubyte, c_void_p
from ctypes.wintypes import BOOL, DWORD, LPWSTR, UINT, WORD

import comtypes
from comtypes import COMMETHOD, GUID, HRESULT, IUnknown

RATE, FRAME = 48000, 4  # samples per second, bytes per stereo sample


class FORMAT(ctypes.Structure):
    _pack_ = 1
    _fields_ = [("tag", WORD), ("channels", WORD), ("rate", DWORD), ("bytes", DWORD), ("align", WORD), ("bits", WORD), ("extra", WORD)]


class IAudioCaptureClient(IUnknown):
    _iid_ = GUID("{C8ADBD64-E71E-48a0-A4DE-185C395CD317}")
    _methods_ = [
        COMMETHOD([], HRESULT, "GetBuffer", (["in"], POINTER(POINTER(c_ubyte))), (["in"], POINTER(UINT)), (["in"], POINTER(DWORD)),
                  (["in"], POINTER(c_uint64)), (["in"], POINTER(c_uint64))),
        COMMETHOD([], HRESULT, "ReleaseBuffer", (["in"], UINT)),
        COMMETHOD([], HRESULT, "GetNextPacketSize", (["in"], POINTER(UINT)))]


class IAudioClient(IUnknown):
    _iid_ = GUID("{1CB9AD4C-DBFA-4c32-B178-C2F568A703B2}")
    _methods_ = [
        COMMETHOD([], HRESULT, "Initialize", (["in"], DWORD), (["in"], DWORD), (["in"], c_int64), (["in"], c_int64),
                  (["in"], POINTER(FORMAT)), (["in"], c_void_p)),
        COMMETHOD([], HRESULT, "GetBufferSize", (["in"], POINTER(UINT))),
        COMMETHOD([], HRESULT, "GetStreamLatency", (["in"], POINTER(c_int64))),
        COMMETHOD([], HRESULT, "GetCurrentPadding", (["in"], POINTER(UINT))),
        COMMETHOD([], HRESULT, "IsFormatSupported", (["in"], DWORD), (["in"], c_void_p), (["in"], c_void_p)),
        COMMETHOD([], HRESULT, "GetMixFormat", (["in"], c_void_p)),
        COMMETHOD([], HRESULT, "GetDevicePeriod", (["in"], c_void_p), (["in"], c_void_p)),
        COMMETHOD([], HRESULT, "Start"), COMMETHOD([], HRESULT, "Stop"), COMMETHOD([], HRESULT, "Reset"),
        COMMETHOD([], HRESULT, "SetEventHandle", (["in"], c_void_p)),
        COMMETHOD([], HRESULT, "GetService", (["in"], POINTER(GUID)), (["in"], POINTER(POINTER(IAudioCaptureClient))))]


class IMMDevice(IUnknown):
    _iid_ = GUID("{D666063F-1587-4E43-81F1-B948E807363F}")
    _methods_ = [
        COMMETHOD([], HRESULT, "Activate", (["in"], POINTER(GUID)), (["in"], DWORD), (["in"], c_void_p), (["in"], POINTER(POINTER(IAudioClient)))),
        COMMETHOD([], HRESULT, "OpenPropertyStore", (["in"], DWORD), (["in"], c_void_p)),
        COMMETHOD([], HRESULT, "GetId", (["in"], POINTER(LPWSTR)))]


class IMMDeviceEnumerator(IUnknown):
    _iid_ = GUID("{A95664D2-9614-4F35-A746-DE8DB63617E6}")
    _methods_ = [
        COMMETHOD([], HRESULT, "EnumAudioEndpoints", (["in"], DWORD), (["in"], DWORD), (["in"], c_void_p)),
        COMMETHOD([], HRESULT, "GetDefaultAudioEndpoint", (["in"], DWORD), (["in"], DWORD), (["in"], POINTER(POINTER(IMMDevice))))]


def _default(enum):
    dev, name = POINTER(IMMDevice)(), LPWSTR()
    enum.GetDefaultAudioEndpoint(0, 0, ctypes.byref(dev))
    dev.GetId(ctypes.byref(name))
    text = name.value
    ctypes.windll.ole32.CoTaskMemFree(name)
    return dev, text


class Sound(threading.Thread):
    """send(pcm bytes) until stop(). Follows along when Windows switches to other speakers or headphones."""

    def __init__(self, send):
        super().__init__(daemon=True)
        self.send, self.running, self.sent = send, True, 0

    def stop(self):
        self.running = False

    def run(self):
        comtypes.CoInitializeEx(0)
        try:
            enum = comtypes.CoCreateInstance(GUID("{BCDE0395-E52F-467C-8E3D-C4579291692E}"), IMMDeviceEnumerator)
            while self.running:
                try:
                    self._capture(enum)
                except comtypes.COMError as e:  # no speakers, or they were just unplugged
                    print("sound:", e)
                    for _ in range(20):
                        if self.running:
                            time.sleep(0.1)
        except OSError:
            pass  # client went away
        finally:
            enum = None
            comtypes.CoUninitialize()

    def _capture(self, enum):
        dev, name = _default(enum)
        client, cap = POINTER(IAudioClient)(), POINTER(IAudioCaptureClient)()
        dev.Activate(ctypes.byref(IAudioClient._iid_), 23, None, ctypes.byref(client))
        fmt = FORMAT(1, 2, RATE, RATE * FRAME, FRAME, 16, 0)
        # shared mode; loopback + let Windows convert to our format
        client.Initialize(0, 0x00020000 | 0x80000000 | 0x08000000, 1_000_000, 0, ctypes.byref(fmt), None)
        client.GetService(ctypes.byref(IAudioCaptureClient._iid_), ctypes.byref(cap))
        client.Start()
        data, n, flags, size = POINTER(c_ubyte)(), UINT(), DWORD(), UINT()
        check = time.monotonic() + 2
        try:
            while self.running:
                out = b""
                cap.GetNextPacketSize(ctypes.byref(size))
                while size.value:
                    cap.GetBuffer(ctypes.byref(data), ctypes.byref(n), ctypes.byref(flags), None, None)
                    out += bytes(n.value * FRAME) if flags.value & 2 else ctypes.string_at(data, n.value * FRAME)
                    cap.ReleaseBuffer(n.value)
                    cap.GetNextPacketSize(ctypes.byref(size))
                if out:
                    self.sent += len(out)
                    self.send(out)
                time.sleep(0.005)
                if time.monotonic() > check:
                    check = time.monotonic() + 2
                    if _default(enum)[1] != name:
                        return
        finally:
            client.Stop()
