import importlib.util,json,os,urllib.request,urllib.error,hashlib
from pathlib import Path
spec=importlib.util.spec_from_file_location("diagnose", "/private/tmp/subject-resolution-provider-diagnostic/diagnose.py")
d=importlib.util.module_from_spec(spec);spec.loader.exec_module(d)
out=Path("/private/tmp/subject-resolution-credential-qualification-20261114/retry-after-owner-update-2/receipt")
out.mkdir(exist_ok=False)
key=os.environ.get("OPENROUTER_API_KEY")
source="process environment" if key else None
if not key:
 for p in [Path("/Users/shuruheel/Code/mindgraph/.env"),Path("/Users/shuruheel/Code/mindgraph/cogmembench/.env")]:
  if p.exists():
   for line in p.read_text().splitlines():
    k,sep,v=line.partition("=")
    if sep and k.strip().removeprefix("export ")=="OPENROUTER_API_KEY":key=v.strip().strip('"').strip("'");source=str(p)
assert key
headers={"Authorization":"Bearer "+key,"Content-Type":"application/json"}
def send(url,body=None):
 try:
  with urllib.request.urlopen(urllib.request.Request(url,body,headers),timeout=60) as r:
   return r.status,json.load(r)
 except urllib.error.HTTPError as e:return e.code,d.sanitized_error(e.code,e.read(16384),key)
 except Exception as e:return 0,{"exception_type":type(e).__name__}
status,result=send("https://openrouter.ai/api/v1/key")
receipt={"http_status":status,"source":source,"credential_accepted":status==200}
if status!=200:receipt["error"]=result
(out/"authentication.json").write_text(json.dumps(receipt,indent=2)+"\n")
print(json.dumps(receipt))
if status!=200:raise SystemExit("Authentication failed; no embedding dispatched")
m=json.loads((d.RUN/"manifest.json").read_text());request=json.loads((d.RUN/"sentinels.json").read_text())[0]
body=dict(request["body"],provider=m["provider_rates"]["openai/text-embedding-3-small"]["provider_preferences"])
(out/"reservation.json").write_text(json.dumps({"authorization":"Owner: Try again now.","bound_microdollars":25,"previous_reservations_microdollars":50,"combined_bound_microdollars":75,"no_retry":True,"request":body},indent=2)+"\n")
status,result=send(m["provider"]["upstream_url"]+request["path"],json.dumps(body).encode())
if status==200:
 receipt={"http_status":status,"usage":result.get("usage"),"model":result.get("model"),"provider":result.get("provider"),"embedding_rows":len(result.get("data",[])),"embedding_dimensions":[len(x.get("embedding",[])) for x in result.get("data",[])],"response_sha256":hashlib.sha256(json.dumps(result,sort_keys=True).encode()).hexdigest()}
else:receipt={"http_status":status,"error":result,"reservation_retained":True}
(out/"embedding.json").write_text(json.dumps(receipt,indent=2)+"\n")
print(json.dumps(receipt))
