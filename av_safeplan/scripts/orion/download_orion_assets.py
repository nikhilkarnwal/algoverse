"""Download pinned official inference assets once and verify all published hashes."""
import concurrent.futures
import hashlib
import json
from pathlib import Path
import shutil
import sys
import time
import urllib.request

root=Path(sys.argv[1]);destination=root/"models";destination.mkdir(exist_ok=True)
revision="5a90e26924101abd8c1f322bae802e109718bc12"
with urllib.request.urlopen("https://huggingface.co/api/models/poleyzdk/Orion/revision/"+revision+"?blobs=true",timeout=30) as response:metadata=json.load(response)
(root/"logs/model-source-metadata.json").write_text(json.dumps(metadata,indent=2)+"\n")
names={"Orion.pth","pretrain_qformer/config.json","pretrain_qformer/generation_config.json","pretrain_qformer/pytorch_model-00001-of-00002.bin","pretrain_qformer/pytorch_model-00002-of-00002.bin","pretrain_qformer/pytorch_model.bin.index.json","pretrain_qformer/tokenizer.model","pretrain_qformer/tokenizer_config.json","pretrain_qformer/special_tokens_map.json"}
files=[f for f in metadata["siblings"] if f["rfilename"] in names]
assert len(files)==len(names)


def download(info):
    name=info["rfilename"];out=destination/name;out.parent.mkdir(parents=True,exist_ok=True)
    assert not out.exists() and not out.with_suffix(out.suffix+".part").exists(),"Refusing to overwrite/retry "+name
    partial=out.with_suffix(out.suffix+".part")
    digest=hashlib.sha256();count=0;last=time.monotonic();start=last
    url="https://huggingface.co/poleyzdk/Orion/resolve/"+revision+"/"+name+"?download=true"
    with urllib.request.urlopen(url,timeout=90) as response,partial.open("xb") as stream:
        while True:
            block=response.read(8*1024**2)
            if not block:break
            stream.write(block);digest.update(block);count+=len(block)
            if time.monotonic()-last>20:
                if shutil.disk_usage(str(root)).free<8*1024**3:raise RuntimeError("8GiB disk floor")
                print(json.dumps(dict(event="progress",file=name,bytes=count,seconds=round(time.monotonic()-start,1))),flush=True);last=time.monotonic()
    assert count==info.get("size",info.get("lfs",{}).get("size")),(name,count)
    expected=info.get("lfs",{}).get("sha256")
    assert expected is None or digest.hexdigest()==expected,"Checksum mismatch "+name
    partial.rename(out)
    record=dict(file=name,bytes=count,sha256=digest.hexdigest(),revision=revision,seconds=round(time.monotonic()-start,2))
    print(json.dumps(dict(event="verified",**record)),flush=True)
    return record


with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
    results=list(pool.map(download,files))
(root/"logs/model-assets-verified.json").write_text(json.dumps(results,indent=2)+"\n")
