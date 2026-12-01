"""Read only ZIP/pickle metadata via HTTP ranges; never fetch tensor payloads."""
import collections
import io
import json
import pickle
from pathlib import Path
import urllib.request
import zipfile

SIZE=38459589956
URL="https://huggingface.co/poleyzdk/Orion/resolve/5a90e26924101abd8c1f322bae802e109718bc12/Orion.pth"


class RemoteFile:
    def __init__(self):self.pos=0;self.fetched=0
    def tell(self):return self.pos
    def seek(self,offset,whence=0):
        self.pos=offset if whence==0 else (self.pos+offset if whence==1 else SIZE+offset)
        return self.pos
    def seekable(self):return True
    def read(self,n=-1):
        if n<0:n=SIZE-self.pos
        n=min(n,SIZE-self.pos)
        if n<=0:return b""
        if n>8*1024**2 or self.fetched+n>20*1024**2:raise RuntimeError("Metadata-only transfer limit")
        request=urllib.request.Request(URL,headers={"Range":"bytes={}-{}".format(self.pos,self.pos+n-1)})
        with urllib.request.urlopen(request,timeout=30) as r:
            if r.status!=206:raise RuntimeError("Server did not honor byte range; refusing full download")
            data=r.read(n)
        self.pos+=len(data);self.fetched+=len(data)
        return data


class StorageType:
    def __init__(self,name):self.name=name


class Tensor:
    def __init__(self,storage,offset,shape,stride,*args):self.storage,self.shape=storage,shape


class MetadataUnpickler(pickle.Unpickler):
    def __init__(self,stream):super().__init__(stream);self.storages={}
    def find_class(self,module,name):
        if module=="torch" and name.endswith("Storage"):return StorageType(name)
        if module=="collections" and name=="OrderedDict":return collections.OrderedDict
        if module=="torch._utils" and name.startswith("_rebuild_tensor"):return Tensor
        if module=="torch._utils" and name.startswith("_rebuild_parameter"):return lambda tensor,*args:tensor
        if module=="torch.torch_version" and name=="TorchVersion":return str
        if module=="builtins" and name=="set":return set
        raise RuntimeError("Unsupported pickle global: {}.{}".format(module,name))
    def persistent_load(self,pid):
        if pid[0]!="storage":raise RuntimeError("Unexpected persistent metadata")
        _,kind,key,device,n=pid[:5]
        value=dict(key=key,dtype=kind.name,numel=n,device=device)
        self.storages[key]=value
        return value


remote=RemoteFile()
with zipfile.ZipFile(remote) as archive:
    entries=archive.infolist()
    entry=next(x for x in entries if x.filename.endswith("/data.pkl") or x.filename=="data.pkl")
    if entry.file_size>8*1024**2:raise RuntimeError("Pickle metadata too large")
    raw=archive.read(entry)
    loader=MetadataUnpickler(io.BytesIO(raw));checkpoint=loader.load()
    state=checkpoint.get("state_dict",checkpoint) if isinstance(checkpoint,dict) else checkpoint
    weights={value.storage["key"]:value.storage for value in state.values() if isinstance(value,Tensor)}
    dtype_sizes={"FloatStorage":4,"HalfStorage":2,"BFloat16Storage":2,"DoubleStorage":8,"LongStorage":8,"IntStorage":4,"ShortStorage":2,"ByteStorage":1,"CharStorage":1,"BoolStorage":1}
    result=dict(checkpoint_keys=list(checkpoint)[:20],metadata_bytes_fetched=remote.fetched,pickle_metadata_bytes=len(raw),state_tensor_entries=sum(isinstance(x,Tensor) for x in state.values()),state_storage_count=len(weights),all_storage_count=len(loader.storages))
    result["state_prefix_numel"]={prefix:sum(value.storage["numel"] for key,value in state.items() if isinstance(value,Tensor) and key.split('.')[0]==prefix) for prefix in sorted({key.split('.')[0] for key,value in state.items() if isinstance(value,Tensor)})}
    for prefix,values in [("state",weights.values()),("all",loader.storages.values())]:
        values=list(values)
        result[prefix+"_storage_bytes"]=sum(x["numel"]*dtype_sizes[x["dtype"]] for x in values)
        result[prefix+"_float16_storage_lower_bound_bytes"]=sum(x["numel"]*(2 if x["dtype"] in ("FloatStorage","DoubleStorage","HalfStorage","BFloat16Storage") else dtype_sizes[x["dtype"]]) for x in values)
        result[prefix+"_dtype_numel"]={dtype:sum(x["numel"] for x in values if x["dtype"]==dtype) for dtype in sorted({x["dtype"] for x in values})}
    print(json.dumps(result,indent=2))
    Path("artifacts/bench2drive/orion-readiness-20261119/checkpoint-metadata.json").write_text(json.dumps(result,indent=2)+"\n")
