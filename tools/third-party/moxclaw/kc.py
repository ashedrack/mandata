# Root's own KC01 check: serializer from sec 7 of v0.3.24 plus the clamp sentence of cd92999; Ed25519 from RFC 8032 sec 6 (pure Python).
import json, hashlib, os, sys
H = os.path.dirname(os.path.abspath(__file__))
def F(s): b = s.encode('utf8'); return str(len(b)) + ':' + s
def num(x): return str(int(x)) if float(x).is_integer() else repr(x)
def nul(x): return '' if x is None else str(x)
def bounds(i, clampfield=True):
    b = i['bounds']
    f = [i['principal'], num(i['issued_at']), i.get('parent_mandate_id') or '', str(b['max_amount']), b['currency'],
         ','.join(sorted(b['allowed_payees'])), str(b['expires_in_days']), str(b['velocity_limit']), nul(b.get('total_budget')), str(b['budget_window_days'])]
    if clampfield and b.get('clamp') is True: f.append('true')
    return '|'.join(map(F, f))
# RFC 8032 Ed25519
p = 2**255 - 19; L = 2**252 + 27742317777372353535851937790883648493
d = -121665 * pow(121666, p - 2, p) % p
def inv(x): return pow(x, p - 2, p)
def add(P, Q):
    X1, Y1, Z1, T1 = P; X2, Y2, Z2, T2 = Q
    A = (Y1 - X1) * (Y2 - X2) % p; B = (Y1 + X1) * (Y2 + X2) % p; C = T1 * 2 * d * T2 % p; D = Z1 * 2 * Z2 % p
    E, F_, G, H_ = B - A, D - C, D + C, B + A
    return (E * F_ % p, G * H_ % p, F_ * G % p, E * H_ % p)
def mul(s, P):
    Q = (0, 1, 1, 0)
    while s:
        if s & 1: Q = add(Q, P)
        P = add(P, P); s >>= 1
    return Q
gy = 4 * inv(5) % p
def recx(y):
    x2 = (y * y - 1) * inv(d * y * y + 1) % p; x = pow(x2, (p + 3) // 8, p)
    if (x * x - x2) % p: x = x * pow(2, (p - 1) // 4, p) % p
    return p - x if x & 1 else x
gx = recx(gy); G = (gx, gy, 1, gx * gy % p)
def enc(P):
    zi = inv(P[2]); x = P[0] * zi % p; y = P[1] * zi % p
    return int.to_bytes(y | ((x & 1) << 255), 32, 'little')
def sha(m): return hashlib.sha512(m).digest()
def keys(seed):
    h = sha(seed); a = int.from_bytes(h[:32], 'little'); a &= (1 << 254) - 8; a |= 1 << 254
    return a, h[32:], enc(mul(a, G))
def sign(seed, m):
    a, pre, A = keys(seed); r = int.from_bytes(sha(pre + m), 'little') % L; R = enc(mul(r, G))
    k = int.from_bytes(sha(R + A + m), 'little') % L
    return R + int.to_bytes((r + k * a) % L, 32, 'little')
if __name__ == '__main__':
    for v in json.load(open(os.path.join(H, 'clamp-credential.json'), encoding='utf8'))['vectors']:
        i, e = v['inputs'], v['expected']
        bp = bounds(i); bh = hashlib.sha256(bp.encode()).hexdigest()
        sp = '|'.join(map(F, [i['mandate_id'], i['agent'], bh, num(i['expires_at'])]))
        seed = bytes.fromhex(v['seed_hex']); sig = sign(seed, sp.encode())
        print(v['id'], 'bounds_payload', bp.encode().hex() == e['bounds_payload_hex'], 'bounds_hash', bh == e['bounds_hash'],
              'payload', sp.encode().hex() == e['payload_hex'], 'pubkey', keys(seed)[2].hex() == v['public_key_hex'], 'signature', sig.hex() == e['signature'])
        print('  without the clamp field, bounds_hash would be', hashlib.sha256(bounds(i, False).encode()).hexdigest()[:16], '(differs:', hashlib.sha256(bounds(i, False).encode()).hexdigest() != e['bounds_hash'], ')')
