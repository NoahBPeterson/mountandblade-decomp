"""voidscan.py: open functions our source gives a return value although no direct caller in the original reads eax after the call."""
import sys,re,struct
sys.path[:0]=["tools/matching","tools/contrib","tools/common","tools/difftest"]
import capstone, task as T
from capstone import x86
from collections import defaultdict
B=0x400000; img=open("work/mb.analysis.bin","rb").read()
md=capstone.Cs(capstone.CS_ARCH_X86,capstone.CS_MODE_32); md.detail=True
rows={r[0]:(r[1],r[3]) for r in T.rows()}
callers=defaultdict(list); lo,hi=0x1000,0x18f000
for p in range(lo,hi):
    if img[p]==0xe8:
        t=(p+5+struct.unpack_from("<i",img,p+1)[0]+B)&0xffffffff
        if t in rows: callers[t].append(p+B)
EAX={x86.X86_REG_EAX,x86.X86_REG_AX,x86.X86_REG_AL,x86.X86_REG_AH}
def fate(a,depth=0,seen=None):
    """read / dead / ret (reaches ret with eax untouched) / ?"""
    seen=seen if seen is not None else set()
    for _ in range(60):
        if a in seen: return "dead"
        seen.add(a)
        i=next(md.disasm(img[a-B:a-B+16],a,1),None)
        if i is None: return "?"
        m=i.mnemonic
        if m=="ret": return "ret"
        r,w=i.regs_access(); r=set(r); w=set(w)
        z=m in("xor","sub") and i.op_str in("eax, eax","al, al")
        if r&EAX and not z:
            return "read"
        if w&EAX or m=="call": return "dead"
        if m=="jmp":
            if i.operands[0].type!=x86.X86_OP_IMM: return "?"
            a=i.operands[0].imm; continue
        if m[0]=="j":
            f=[fate(i.operands[0].imm,depth+1,seen),fate(a+i.size,depth+1,seen)] if depth<6 else ["?"]
            for k in("read","?","ret"):
                if k in f: return k
            return "dead"
        a+=i.size
    return "?"
out=[]
for va,(lev,src) in sorted(rows.items(),key=lambda x:x[1][0]):
    s=open(src,encoding="utf-8",errors="surrogateescape").read(); m=re.search(r"^// @ 0x0*%x\b[^\n]*\n((?:[^\n]*\n){1,30})"%va,s,re.M)
    if not m: continue
    sig="\n".join(l.split("//")[0] for l in m.group(1).split("\n") if not l.startswith(("//","#"))).split("{")[0].replace("\n"," ").strip(); c=callers[va]
    if not c: continue
    f=[fate(x+5) for x in c]; void=bool(re.search(r"\bvoid\s+(?!\*)(?:__\w+\s+)?[\w:<>~]+\s*\(",sig)) 
    if not void and "read" not in f and "?" not in f and "~" not in sig and not re.search(r"\b(\w+)::\1\(",sig) and not re.match(r"(?:static |inline |MB_NOINLINE |template )*(?:float|double|(?:rgl::)?(?:vector4|quaternion|matrix)|tstring)\s+(?!\*)",sig): out.append(("VOID?",lev,va,f,sig))
    if void and "read" in f: out.append(("VALUE?",lev,va,f,sig))
for o in out: print("%s lev %d %08x read%d dead%d ret%d ?%d  %s"%(o[0],o[1],o[2],*[o[3].count(k) for k in("read","dead","ret","?")],o[4][:120]))
print(len(rows),"open,",sum(1 for v in rows if callers[v]),"with direct callers")
