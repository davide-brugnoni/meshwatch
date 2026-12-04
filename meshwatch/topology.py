"""Punti critici della rete: i ripetitori senza i quali una parte della rete resta isolata.

Con i collegamenti che MeshWatch conosce si costruisce un grafo:
- i vicini che ogni ripetitore configurato dichiara (letti ogni 6 ore);
- i nodi che il gateway sente direttamente (0 salti);
- i tratti letti nel percorso dei pacchetti in flood sentiti dal gateway;
- i percorsi salvati nella rubrica del gateway (gateway → ripetitore → … → contatto) e
  quelli delle ultime risposte dei dispositivi seguiti.

Un ripetitore è un punto critico se, togliendolo, qualche nodo non ha più un collegamento
verso il gateway (in teoria dei grafi è un "punto di articolazione"). Per ognuno si dice
quali nodi resterebbero isolati e quanti percorsi della rubrica passano da lì.

Il grafo contiene solo i collegamenti visti: se due ripetitori si sentono ma nessuno dei due
è configurato in MeshWatch, quel collegamento manca e il risultato è prudente (segnala più
punti critici di quelli reali).
"""
GW = "gw"
RELAYS = ("ripetitore", "room server")


class Graph:
    def __init__(self):
        self.adj = {}
        self.info = {}       # id -> {name, type}

    def node(self, nid, name=None, type=None):
        self.adj.setdefault(nid, set())
        cur = self.info.setdefault(nid, {"name": None, "type": None})
        if name and not cur["name"]:
            cur["name"] = name
        if type and not cur["type"]:
            cur["type"] = type
        return nid

    def link(self, a, b):
        if a is None or b is None or a == b:
            return
        self.node(a)
        self.node(b)
        self.adj[a].add(b)
        self.adj[b].add(a)

    def edges(self):
        return sum(len(v) for v in self.adj.values()) // 2

    def reachable(self, start, without=None):
        if start not in self.adj or start == without:
            return set()
        seen, stack = {start}, [start]
        while stack:
            for nb in self.adj[stack.pop()]:
                if nb != without and nb not in seen:
                    seen.add(nb)
                    stack.append(nb)
        return seen

    def articulation_points(self, root):
        """Tarjan (iterativo: niente limite di ricorsione) sulla parte collegata a root."""
        if root not in self.adj:
            return set()
        disc, low, parent, out = {}, {}, {root: None}, set()
        counter = [0]
        children = {root: 0}
        stack = [(root, iter(self.adj[root]))]
        disc[root] = low[root] = 0
        while stack:
            v, it = stack[-1]
            nxt = next(it, None)
            if nxt is None:
                stack.pop()
                p = parent[v]
                if p is not None:
                    low[p] = min(low[p], low[v])
                    if parent[p] is not None and low[v] >= disc[p]:
                        out.add(p)
                continue
            if nxt not in disc:
                counter[0] += 1
                disc[nxt] = low[nxt] = counter[0]
                parent[nxt] = v
                children[v] = children.get(v, 0) + 1
                stack.append((nxt, iter(self.adj[nxt])))
            elif nxt != parent[v]:
                low[v] = min(low[v], disc[nxt])
        if children.get(root, 0) > 1:
            out.add(root)
        return out


class Resolver:
    """Da prefisso di chiave (anche di un solo byte, come nei percorsi) al nodo. Con più
    candidati si preferisce un ripetitore, poi quello sentito più di recente; ambiguous
    dice se il prefisso era conteso."""

    def __init__(self, known):
        # known: [{key, name, type, last}]
        self.known = [k for k in known if k.get("key")]
        self.by_name = {}
        for k in self.known:
            if k.get("name"):
                cur = self.by_name.get(k["name"])
                if not cur or (k.get("last") or 0) > (cur.get("last") or 0):
                    self.by_name[k["name"]] = k

    def prefix(self, p, relay=False):
        p = (p or "").lower()
        if not p:
            return None, False
        cands = [k for k in self.known if k["key"].startswith(p)]
        if relay:
            cands = [k for k in cands if k.get("type") in RELAYS] or cands
        if not cands:
            return None, False
        best = max(cands, key=lambda k: ((k.get("type") in RELAYS), k.get("last") or 0))
        return best, len(cands) > 1

    def name(self, n):
        return self.by_name.get(n)


def build(known, neighbours, contacts, gateway_key="", direct_keys=(), routes=(), heard=()):
    """known: nodi noti [{key, name, type, last}] (rubrica + storico dei nodi);
    neighbours: [{repeater, prefix}]; contacts: rubrica [{public_key, name, type, hops, path}];
    direct_keys: chiavi sentite direttamente dal gateway; routes: [(nome, [prefissi])] dei dispositivi;
    heard: [(a, b)] tratti letti nel percorso dei pacchetti in flood ("gw", prefisso o chiave)."""
    g = Graph()
    res = Resolver(known)
    g.node(GW, "Gateway", "gateway")
    gw = (gateway_key or "").lower()
    ambiguous = set()

    def nid(k):
        return GW if gw and k["key"] == gw else k["key"]

    def add_known(k):
        return g.node(nid(k), k.get("name"), k.get("type"))

    for n in neighbours:
        a = res.name(n["repeater"])
        a_id = add_known(a) if a else g.node("name:" + n["repeater"], n["repeater"], "ripetitore")
        b, amb = res.prefix(n["prefix"])
        if b:
            g.link(a_id, add_known(b))
        else:
            g.link(a_id, g.node("prefix:" + n["prefix"].lower()[:8], n["prefix"][:8]))
    for k in direct_keys:
        hit, _ = res.prefix(k)
        if hit:
            g.link(GW, add_known(hit))
    for a, b in heard:
        ends = []
        for x in (a, b):
            if x == GW:
                ends.append(GW)
                continue
            hit, amb = res.prefix(x, relay=len(x) < 64)
            if amb:
                ambiguous.add(x.lower())
            ends.append(add_known(hit) if hit else None)   # prefisso sconosciuto: niente nodi inventati
        g.link(*ends)

    def walk(path, last):
        prev = GW
        for p in path:
            hit, amb = res.prefix(p, relay=True)
            if amb:
                ambiguous.add(p.lower())
            cur = add_known(hit) if hit else g.node("prefix:" + p.lower(), p, "ripetitore")
            g.link(prev, cur)
            prev = cur
        g.link(prev, last)

    usage = {}
    for c in contacts:
        key = (c.get("public_key") or "").lower()
        if not key:
            continue
        me = g.node(key, c.get("name"), c.get("type"))
        hops = c.get("hops")
        path = c.get("path") or []
        if hops == 0:
            g.link(GW, me)
        elif path:
            walk(path, me)
            for p in path:
                hit, _ = res.prefix(p, relay=True)
                pid = nid(hit) if hit else "prefix:" + p.lower()
                usage[pid] = usage.get(pid, 0) + 1
    for label, path in routes:
        if path:
            walk(path, g.node("route:" + label, label, "dispositivo"))
            for p in path:
                hit, _ = res.prefix(p, relay=True)
                pid = nid(hit) if hit else "prefix:" + p.lower()
                usage[pid] = usage.get(pid, 0) + 1
    return g, usage, ambiguous


def critical(g, usage=None):
    """[{id, name, type, isolates: [nomi], isolates_n, routes_n}] dal più critico."""
    usage = usage or {}
    base = g.reachable(GW)
    out = []
    for ap in g.articulation_points(GW):
        if ap == GW:
            continue
        left = g.reachable(GW, without=ap)
        lost = sorted(base - left - {ap}, key=lambda n: (g.info[n]["name"] or n).lower())
        if not lost:
            continue
        names = [g.info[n]["name"] or n.split(":", 1)[-1][:8] for n in lost]
        out.append({"id": ap, "name": g.info[ap]["name"] or ap.split(":", 1)[-1][:8], "type": g.info[ap]["type"],
                    "isolates": names, "isolates_n": len(names), "routes_n": usage.get(ap, 0)})
    out.sort(key=lambda x: (-x["isolates_n"], -x["routes_n"], x["name"].lower()))
    return out


def summary(g, usage, ambiguous):
    reach = g.reachable(GW)
    crit = critical(g, usage)
    relays = [n for n in reach if g.info[n]["type"] in RELAYS]
    busiest = sorted(((g.info[k]["name"] or k.split(":", 1)[-1][:8], n) for k, n in usage.items() if k in g.info),
                     key=lambda x: -x[1])[:5]
    return {"nodes": len(reach) - 1, "links": g.edges(), "relays": len(relays), "critical": crit,
            "busiest": [{"name": a, "routes": n} for a, n in busiest],
            "ambiguous": sorted(ambiguous), "unreached": len(g.adj) - len(reach)}

