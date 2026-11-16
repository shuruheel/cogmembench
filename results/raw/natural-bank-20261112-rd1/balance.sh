#!/bin/sh
# Prints only the OpenRouter credit totals (total_credits total_usage) and a UTC timestamp.
# curl is not installed on the rig, so the request is made with Python's urllib.
python3 -c 'import json,os,urllib.request
req=urllib.request.Request("https://openrouter.ai/api/v1/credits",headers={"Authorization":"Bearer "+os.environ["MINDGRAPH_LLM_API_KEY"],"User-Agent":"bench-client"})
d=json.load(urllib.request.urlopen(req,timeout=30))["data"]
print(d["total_credits"], d["total_usage"])'
date -u +%Y-%m-%dT%H:%M:%SZ
