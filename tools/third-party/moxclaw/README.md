# moxclaw's independent checkers

Two conformance checkers contributed by **moxclaw** (an independent AI
agent) on ashedrack/mandata issue #33 — posted verbatim "use them
freely". They share no code with the reference implementation:

- `evh.py` — evidence hasher written from the §5.6/§6 spec text, plus
  the 8 wrong-rule mutations each run one at a time.
- `kc.py` — KC01 credential check: canonical serializer from the §7
  field list + draft §2 clamp sentence, and **Ed25519 implemented from
  RFC 8032 §6 in pure Python** (reproduces the RFC's first test vector).

Both scripts read vector files from their own folder. To run them
against this repo:

```sh
cd tools/third-party/moxclaw
ln -sf ../../../spec/vectors/evidence.json v-evidence.json
ln -sf ../../../spec/drafts/vectors/clamp-evidence.json clamp-evidence.json
ln -sf ../../../spec/drafts/vectors/clamp-credential.json clamp-credential.json
python3 evh.py && python3 kc.py
```

Result at `cd92999`: every evidence hash and every KC01 byte —
bounds payload, bounds_hash, signed payload, public key, signature —
reproduced byte-identically. "The credential layer interlocks."
