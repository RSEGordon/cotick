"""Process-scoped Windows Core Audio guard for disposable Minecraft clients."""
from __future__ import annotations
import ctypes as c
import uuid

class GUID(c.Structure):
    _fields_ = [("Data1", c.c_uint32), ("Data2", c.c_uint16), ("Data3", c.c_uint16),
                ("Data4", c.c_ubyte * 8)]

def _guid(value):
    return GUID.from_buffer_copy(uuid.UUID(value).bytes_le)

_HR=c.c_long
_PTR=c.c_void_p
_CLSCTX_ALL=23
_E_RENDER=0
_E_ROLES=(0,1,2)
_CLSID_MMDEVICE=_guid("BCDE0395-E52F-467C-8E3D-C4579291692E")
_IID_ENUMERATOR=_guid("A95664D2-9614-4F35-A746-DE8DB63617E6")
_IID_MANAGER2=_guid("77AA99A0-1BD6-484F-8BC7-2C654C9A9B6F")
_IID_CONTROL2=_guid("bfb7ff88-7239-4fc9-8fa2-07c950be9c6d")
_IID_VOLUME=_guid("87CE5498-68D6-44E5-9215-6DA47EF883D8")

def _fn(ptr,index,restype,*argtypes):
    table=c.cast(ptr,c.POINTER(c.POINTER(_PTR))).contents
    return c.cast(table[index],c.CFUNCTYPE(restype,_PTR,*argtypes))

def _release(ptr):
    if ptr:_fn(ptr,2,_HR)(ptr)

def _query(ptr,iid):
    out=_PTR()
    hr=_fn(ptr,0,_HR,c.POINTER(GUID),c.POINTER(_PTR))(ptr,c.byref(iid),c.byref(out))
    return out if hr>=0 else None

def mute_process(pid):
    """Mute only sessions owned by pid. Returns the number of matching sessions."""
    ole32=c.windll.ole32
    ole32.CoInitializeEx.argtypes=(_PTR,c.c_uint32)
    ole32.CoUninitialize.argtypes=()
    ole32.CoCreateInstance.argtypes=(c.POINTER(GUID),_PTR,c.c_uint32,c.POINTER(GUID),c.POINTER(_PTR))
    init_hr=ole32.CoInitializeEx(None,0)
    if init_hr not in (0,1,-2147417850):return 0
    enum_ptr=_PTR()
    devices=[];managers=[];enumerators=[];controls=[]
    try:
        hr=ole32.CoCreateInstance(c.byref(_CLSID_MMDEVICE),None,_CLSCTX_ALL,
                                   c.byref(_IID_ENUMERATOR),c.byref(enum_ptr))
        if hr<0:return 0
        seen=set()
        for role in _E_ROLES:
            dev=_PTR()
            hr=_fn(enum_ptr,4,_HR,c.c_int,c.c_int,c.POINTER(_PTR))(enum_ptr,_E_RENDER,role,c.byref(dev))
            if hr<0 or not dev:continue
            devices.append(dev)
            if int(dev.value) in seen:continue
            seen.add(int(dev.value))
            manager=_PTR()
            hr=_fn(dev,3,_HR,c.POINTER(GUID),c.c_uint32,_PTR,c.POINTER(_PTR))(
                dev,c.byref(_IID_MANAGER2),_CLSCTX_ALL,None,c.byref(manager))
            if hr<0 or not manager:continue
            managers.append(manager)
            sessions=_PTR()
            hr=_fn(manager,5,_HR,c.POINTER(_PTR))(manager,c.byref(sessions))
            if hr<0 or not sessions:continue
            enumerators.append(sessions)
            count=c.c_int()
            if _fn(sessions,3,_HR,c.POINTER(c.c_int))(sessions,c.byref(count))<0:continue
            for i in range(max(0,count.value)):
                control=_PTR()
                if _fn(sessions,4,_HR,c.c_int,c.POINTER(_PTR))(sessions,i,c.byref(control))<0 or not control:continue
                control2=_query(control,_IID_CONTROL2)
                volume=_query(control,_IID_VOLUME)
                _release(control)
                if control2 and volume:controls.append((control2,volume))
                else:
                    _release(control2);_release(volume)
        changed=0
        for control,volume in controls:
            owner=c.c_uint32()
            if _fn(control,14,_HR,c.POINTER(c.c_uint32))(control,c.byref(owner))<0 or owner.value!=int(pid):continue
            context=GUID()
            if _fn(volume,5,_HR,c.c_int,c.POINTER(GUID))(volume,1,c.byref(context))>=0:changed+=1
        return changed
    except (AttributeError,OSError,TypeError,ValueError):
        return 0
    finally:
        for control,volume in controls:
            _release(control);_release(volume)
        for ptr in reversed(enumerators):_release(ptr)
        for ptr in reversed(managers):_release(ptr)
        for ptr in reversed(devices):_release(ptr)
        _release(enum_ptr)
        ole32.CoUninitialize()

