"""Prioritize course pronunciations and match protected mathematical phrases before adding pauses."""
import json
import re
from pathlib import Path

DICTIONARY = Path(__file__).resolve().parents[1]/"references"/"math-lexicon"/"zh-calculus.json"


def matches(text, entries):
    """Left-to-right lexical selection; resolve same-start alternatives by priority and length."""
    candidates={}
    for entry in entries:
        for form in entry["forms"]:
            token=re.escape(form)
            if form.isascii() and form.isalpha():
                token=r"(?<![A-Za-z])"+token+r"(?![A-Za-z])"
            for m in re.finditer(token,text):
                candidates.setdefault(m.start(),[]).append((m.end(),entry))
    selected=[]
    stop=0
    for start,options in sorted(candidates.items()):
        if start<stop:
            continue
        stop,entry=max(options,key=lambda pair:(pair[1].get("priority",0),pair[0]))
        selected.append((start,stop,entry))
    return selected


def formula_glyphs(u):
    """Bind terms to actual math nodes on pages without stroke-level semantics."""
    from .vector_parser import VectorFallback, parse_math
    source=u.get("source_latex")
    formulas=[source] if source else [a or b for a,b in re.findall(
        r"\$([^$\n]+)\$|\\\((.*?)\\\)",u.get("source_text",""))]
    glyphs=set()
    for tex in formulas:
        try:
            nodes=[parse_math(tex)]
        except VectorFallback:
            continue
        while nodes:
            node=nodes.pop()
            if node.kind=="glyph":
                glyphs.add(node.value)
            nodes.extend(node.children)
    return glyphs


def annotate(u, lex):
    text=u["spoken_text"]
    protected=[dict(forms=[word]) for word in lex["protected_terms"]]
    guards=[dict(start=a,end=b,text=text[a:b]) for a,b,_ in matches(text,protected)]
    if guards:
        u["protected_terms"]=guards
    semantics={b["semantic"] for b in u["bindings"] if "semantic" in b}
    if not semantics or semantics=={""}:
        semantics=formula_glyphs(u)
    entries=[e for e in lex["pronunciations"] if not e.get("semantic") or semantics.intersection(e["semantic"])]
    spans=[]
    breaks=[]
    for start,end,e in matches(text,entries):
        label=text[start:end]
        spans.append(dict(start=start,end=end,text=label,term_id=e["term_id"],language=e["language"],
                          phonemes=e["phonemes"],alphabet=e["alphabet"],atomic=True,
                          reference_text=e.get("reference_text",label),priority=e["priority"],explicit_pronunciation=True))
        if e.get("native_only"):
            # This reading has native controls but no verified legacy recording.
            spans[-1].update(native_required=True, explicit_pronunciation=False)
        if any(text.startswith(follow,end) for follow in e.get("break_before_next",[])):
            breaks.append(dict(after=end,kind="short",term_id=e["term_id"]))
    # A clause transition adjoining a mathematical noun belongs after the
    # entire longest-matched term, including compounds such as 曲线积分.
    for guard in guards:
        end=guard["end"]
        if any(text.startswith(word,end) for word in lex.get("clause_transitions",[])):
            if not any(b["after"]==end for b in breaks):
                breaks.append(dict(after=end,kind="short",protected_term=guard["text"]))
    breaks.sort(key=lambda b:b["after"])
    if spans:
        u["pronunciation_spans"]=spans
    if breaks:
        u["phrase_breaks"]=breaks
        # Preserve authored TTS aliases. For the identical script the half-open
        # speech offsets can be used directly; other providers consume phrase_breaks.
        if u["tts_text"]==text:
            for b in reversed(breaks):
                pos=b["after"]
                u["tts_text"]=u["tts_text"][:pos]+"，"+u["tts_text"][pos:]


def lexical_synthesis_units(u):
    """Keep compounds as a single prosodic unit even if an inner symbol has a recorded sound."""
    text=u["spoken_text"]
    explicit=[s for s in u.get("pronunciation_spans",[]) if s.get("explicit_pronunciation")]
    protected=u.get("protected_terms",[])
    windows=[]
    for part in [*protected,*explicit]:
        a,b=part["start"],part["end"]
        if not (0<=a<b<=len(text)) or text[a:b]!=part["text"]:
            raise ValueError("Stale mathematical term offsets in the narration plan")
        windows.append((a,b))
    merged=[]
    for a,b in sorted(windows):
        if merged and a < merged[-1][1]:
            merged[-1]=(merged[-1][0],max(b,merged[-1][1]))
        else:
            merged.append((a,b))
    bounds={0,len(text),*(n for window in merged for n in window)}
    pauses={}
    for mark in u.get("phrase_breaks",[]):
        pos=mark["after"]
        if not 0<pos<=len(text) or any(a<pos<b for a,b in merged):
            raise ValueError("Requested pause lies inside a protected mathematical term")
        bounds.add(pos)
        pauses[pos]=int(mark.get("pause_ms",200))
    positions=sorted(bounds)
    units=[]
    for a,b in zip(positions,positions[1:]):
        spans=[s for s in explicit if a<=s["start"]<s["end"]<=b]
        units.append(dict(start=a,end=b,text=text[a:b],protected=(a,b) in merged,spans=spans,
                          pause_after_ms=pauses.get(b,0)))
    return units


def apply_lexicon(utterances,folder=None):
    directory=Path(folder) if folder is not None else DICTIONARY.parent
    source=json.loads((directory/DICTIONARY.name).read_text(encoding="utf8"))
    greek=json.loads((directory/"greek-letters.json").read_text(encoding="utf8"))
    rules={entry["term_id"]:entry for entry in source["pronunciations"]}
    for row in greek["letters"]:
        target=row.get("pronunciation")
        if target is None:
            continue
        # Keep the reviewed Chinese reference-token alignment for phi and psi.
        rule=rules.get(target["term_id"])
        if rule is None:
            rule=dict(forms=[row["name"]], priority=100)
            source["pronunciations"].append(rule)
        rule.update({key:target[key] for key in ("term_id","language","alphabet","phonemes")})
        rule["semantic"]=[row["lower"],row["upper"],*row["variants"]]
    for u in utterances:
        annotate(u,source)
    return source["version"]
