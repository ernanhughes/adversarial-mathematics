"""Run with sage -python precision.py; compare exact and rounded arithmetic."""

import json

from sage.all import QQ, RDF

n = QQ(10)**16
a = RDF(10)**16
exact = (n+1)-n
rounded = (a+RDF(1))-a
assert exact == 1 and rounded == 0
print(json.dumps({"status":"passed", "exact_result":str(exact),
                  "rounded_result":str(rounded), "classification":"illustrative_computation"}))
