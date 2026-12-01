"""Conservative classroom speech for reviewed TeX using the board parser's AST."""
from contextvars import ContextVar
from pathlib import Path
import json

from .vector_parser import Node, parse_math

DIGITS = "零一二三四五六七八九"
GREEK_TABLE = Path(__file__).resolve().parents[1] / "references/math-lexicon/greek-letters.json"
def greek_aliases(path=GREEK_TABLE):
    table = json.loads(Path(path).read_text(encoding="utf8"))
    return {symbol: row["name"] for row in table["letters"]
            for symbol in [row["lower"], row["upper"], *row["variants"]]}


LETTERS = greek_aliases()
COURSE_ALIASES = ContextVar("course_math_aliases", default=LETTERS)
RELATIONS = {"=":"等于","≤":"小于等于","≥":"大于等于",">":"大于","<":"小于","≠":"不等于","∈":"属于"}
FUNCTIONS = {"f","g","h","F","φ","ϕ","ψ","Φ","Ψ"}


class ReadingReview(ValueError):
    """Require context instead of inferring the meaning of an ambiguous formula."""


def numeral(text):
    if not text.isascii() or not text.isdigit():
        raise ReadingReview(f"需核对数值 {text}")
    if len(text) > 4 or (len(text)>1 and text.startswith("0")):
        return "".join(DIGITS[int(c)] for c in text)
    out=""
    for i,c in enumerate(text):
        place=len(text)-i-1
        digit=int(c)
        if digit:
            if not (digit==1 and place==1 and not out):
                out+=DIGITS[digit]
            out+=("", "十", "百", "千")[place]
        elif place and out and not out.endswith("零") and any(x!="0" for x in text[i+1:]):
            out+="零"
    return out or "零"


def glyph(node):
    return node.value if node.kind=="glyph" else ""


def atoms(node):
    """Group literal delimiters left by the typesetting parser."""
    nodes=node.children if node.kind=="row" else (node,)
    seq=[]
    stack=[]
    pairs={"(":")","[":"]","{":"}"}
    for n in nodes:
        if n.kind=="space":
            continue
        c=glyph(n)
        script=n if n.kind=="script" and glyph(n.children[0]) in pairs.values() else None
        if script:
            c=glyph(script.children[0])
        if c in pairs:
            stack.append((c,seq));seq=[]
        elif c in pairs.values():
            if not stack or pairs[stack[-1][0]]!=c:
                raise ReadingReview("定界符或区间端点配对需确认")
            opening,outer=stack.pop()
            group=Node("delimited",opening+c,(Node("row",children=tuple(seq)),))
            seq=outer
            if script:
                group=Node("script",children=(group,*script.children[1:]))
            seq.append(group)
        elif n.kind=="font":
            seq.extend(atoms(n.children[0]))
        else:
            seq.append(n)
    if stack:
        raise ReadingReview("定界符不完整")
    return seq


def divide(nodes,symbols):
    for i,n in enumerate(nodes):
        if glyph(n) in symbols:
            return nodes[:i],glyph(n),nodes[i+1:]
    return None


def flat(nodes):
    return "".join(glyph(n) for n in nodes) if all(n.kind=="glyph" for n in nodes) else ""


def grouped(nodes):
    if len(nodes)==1 and nodes[0].kind=="delimited" and nodes[0].value=="()":
        nodes=atoms(nodes[0].children[0])
    value=sequence(nodes)
    if divide(nodes,{"+"}):
        return value+" 的和"
    if divide(nodes,{"-"}):
        return value+" 的差"
    return value


def fraction(num,den):
    if not num or not den:
        raise ReadingReview("分式缺少分子或分母")
    if any(divide(seq,{"+","-"}) or any(n.kind=="delimited" for n in seq) for seq in (num,den)):
        return grouped(num)+"，除以 "+grouped(den)
    return sequence(den)+"分之"+sequence(num)


def expression(node):
    if node.kind in ("row","font"):
        return sequence(atoms(node))
    if node.kind=="glyph":
        if node.value.isascii() and node.value.isalpha():
            return node.value
        if node.value.isascii() and node.value.isdigit():
            return numeral(node.value)
        if node.value in COURSE_ALIASES.get():
            return COURSE_ALIASES.get()[node.value]
    if node.kind=="fraction":
        return fraction(atoms(node.children[0]),atoms(node.children[1]))
    if node.kind=="radical":
        index,radicand=node.children
        inside=atoms(radicand)
        name=sequence(inside)
        if index.kind!="empty":
            return name+" 的 "+expression(index)+" 次方根"
        return name+"，整体开平方" if divide(inside,{"+","-","/","×","·"}) else "根号 "+name
    if node.kind=="script":
        base,sub,sup=node.children
        name=expression(base)
        if sub.kind!="empty":
            index=expression(sub)
            if sup.kind=="empty" and divide(atoms(sub),{"+","-","/","×","·"}):
                name="编号为 "+index.replace("，"," ")+" 的 "+name
            else:
                name+=(" " if sup.kind=="empty" else " 下标 ")+index
        if sup.kind!="empty":
            power=expression(sup)
            if sub.kind!="empty" and not flat(atoms(sup)).lstrip("+-").isdigit():
                # Both positions are visible. A symbolic upper index alone
                # cannot establish whether this is a power or a tensor index.
                name+="，上标 "+power
            else:
                name+={"二":" 平方","三":" 立方"}.get(power," 的 "+power+" 次方")
        return name
    if node.kind=="operator":
        raise ReadingReview(f"函数 {node.value} 的课程读法待确认")
    if node.kind=="delimited":
        inner=atoms(node.children[0])
        parts=divide(inner,{","})
        if node.value=="[]" and parts:
            return "从 "+sequence(parts[0])+" 到 "+sequence(parts[2])+" 的闭区间"
        if node.value=="{}":
            builder=divide(inner,{"|"})
            if builder:
                variables=builder[0]
                if len(variables)==1 and variables[0].kind=="delimited":
                    variables=atoms(variables[0].children[0])
                return "满足 "+sequence(builder[2])+" 的 "+sequence(variables)+" 的集合"
        if node.value=="()" and not parts:
            return grouped(inner)
        raise ReadingReview("区间、点坐标或定界符的含义待确认")
    raise ReadingReview(f"需指定数学对象的口读：{node.kind} {node.value}")


def integral(nodes):
    head=nodes[0]
    base,sub,sup=(head.children if head.kind=="script" else (head,Node("empty"),Node("empty")))
    body=nodes[1:]
    if glyph(base)=="∬" and sup.kind=="empty" and sub.kind!="empty" and flat(body[-2:])=="dσ":
        return sequence(body[:-2])+" 在区域 "+expression(sub)+" 上的二重积分"
    if glyph(base)=="∫" and sub.kind!="empty" and sup.kind!="empty":
        prefix="从 "+expression(sub)+" 到 "+expression(sup)+"，"
        if len(body)>=3 and glyph(body[0])=="d" and glyph(body[1]).isalpha():
            return prefix+sequence(body[2:])+" 对 "+expression(body[1])+" 的定积分"
        if len(body)>=3 and glyph(body[-2])=="d" and glyph(body[-1]).isalpha():
            if len(body)==3 and body[0].kind=="delimited" and body[0].value=="[]":
                body=[*atoms(body[0].children[0]),*body[-2:]]
            return prefix+sequence(body[:-2])+" 对 "+expression(body[-1])+" 的定积分"
    raise ReadingReview("积分限与微分变量需确认")

def sequence(nodes):
    while nodes and glyph(nodes[-1]) in (",",".","。"):
        nodes=nodes[:-1]
    if not nodes:
        raise ReadingReview("空表达式")
    relation=divide(nodes,RELATIONS)
    if relation:
        lhs,sign,rhs=relation
        if not lhs:
            if sign=="=":
                return "等于 "+sequence(rhs)
            raise ReadingReview("缺少关系式左项")
        if sign=="=" and flat(rhs)=="0,2":
            return sequence(lhs)+" 等于零或二"
        return sequence(lhs)+" "+RELATIONS[sign]+" "+sequence(rhs)
    head=nodes[0]
    base=head.children[0] if head.kind=="script" else head
    if glyph(base) in ("∫","∬"):
        return integral(nodes)
    comma=divide(nodes,{","})
    if comma:
        return sequence(comma[0])+"，"+sequence(comma[2])
    binary=divide(nodes,{"+","-"})
    if binary:
        left,op,right=binary
        # Read each term in order; binary subtraction is not associative.
        if not left:
            return ("负 " if op=="-" else "正 ")+sequence(right)
        return sequence(left)+("，加" if op=="+" else "，减")+sequence(right)
    if glyph(base) in ("∑","∏"):
        if head.kind!="script" or len(nodes)<2:
            raise ReadingReview("求和或连乘需要明确指标、上下限与项")
        _,sub,sup=head.children
        assignment=divide(atoms(sub),{"="})
        if not assignment or len(assignment[0])!=1 or not glyph(assignment[0][0]).isalpha() or sup.kind=="empty":
            raise ReadingReview("求和或连乘的指标和上下限需确认")
        variable=sequence(assignment[0])
        return ("对 "+variable+" 从 "+sequence(assignment[2])+" 到 "+expression(sup)
                +(" 求和，每项是 " if glyph(base)=="∑" else " 连乘，每项是 ")+sequence(nodes[1:]))
    binary=divide(nodes,{"×","·","÷","/"})
    if binary:
        left,op,right=binary
        if op=="/":
            if divide(right,{"×","·","÷","/"}):
                raise ReadingReview("连续乘除的口语分组需确认")
            return fraction(left,right)
        return grouped(left)+(" 乘 " if op in ("×","·") else " 除以 ")+grouped(right)
    # Multiple digits form a number; adjacent independent factors are multiplication.
    spoken=[]
    i=0
    while i<len(nodes):
        n=nodes[i]
        c=glyph(n)
        if c.isascii() and c.isdigit():
            j=i+1
            while j<len(nodes) and glyph(nodes[j]).isascii() and glyph(nodes[j]).isdigit():
                j+=1
            value=numeral(flat(nodes[i:j]))
            i=j
        else:
            name=n.children[0] if n.kind=="script" else n
            if n.kind=="script" and glyph(name) in FUNCTIONS and n.children[2].kind!="empty":
                raise ReadingReview("需确认函数上标是导数、幂还是迭代")
            if n.kind=="script" and name.kind=="delimited" and name.value=="[]":
                left,right=n.children[1:]
                if "empty" in (left.kind,right.kind):
                    raise ReadingReview("缺少求值上限或下限")
                value=sequence(atoms(name.children[0]))+"，取上限 "+expression(right)+"、下限 "+expression(left)+"，作差"
                i+=1
                spoken.append(value);continue
            j=i+1
            primes=0
            while j<len(nodes) and glyph(nodes[j]) in ("'","′"):
                j+=1;primes+=1
            if glyph(name) in FUNCTIONS and j<len(nodes) and nodes[j].kind=="delimited" and nodes[j].value=="()":
                fname=expression(n)
                if primes:
                    fname+=(" 撇" if primes==1 else " 两撇" if primes==2 else " "+numeral(str(primes))+" 撇")
                args=atoms(nodes[j].children[0])
                if divide(args,{"+","-","/","×","·"}):
                    value=fname+" 在 "+sequence(args).replace("，加"," 加").replace("，减"," 减")+" 处的值"
                else:
                    value=fname+" "+sequence(args).replace("，"," ")
                i=j+1
            else:
                value=expression(n);i+=1
        spoken.append(value)
    return " 乘 ".join(spoken)


def read_math(tex, meaning=None):
    """Read an expression. Resolve ambiguous notation only using confirmed IR context."""
    nodes=atoms(parse_math(tex))
    if meaning in ("paired_indices", "indexed_power"):
        if len(nodes)!=1 or nodes[0].kind!="script":
            raise ReadingReview("成对指标标注与公式不匹配")
        base,sub,sup=nodes[0].children
        if "empty" in (sub.kind,sup.kind) or not glyph(base).isalpha():
            raise ReadingReview("需要有两个指标的字母")
        name=expression(base)+" 下标 "+expression(sub)
        power=expression(sup)
        if meaning=="paired_indices":
            return name+"，上标 "+power
        return name+{"二":" 平方","三":" 立方"}.get(power," 的 "+power+" 次方")
    if meaning in ("open_interval","point"):
        if len(nodes)!=1 or nodes[0].kind!="delimited" or nodes[0].value!="()":
            raise ReadingReview("区间或坐标标注与公式不匹配")
        split=divide(atoms(nodes[0].children[0]),{","})
        if not split:
            raise ReadingReview("区间或坐标缺少端点")
        left,right=sequence(split[0]),sequence(split[2])
        return "从 "+left+" 到 "+right+" 的开区间" if meaning=="open_interval" else "坐标为 "+left+"、"+right+" 的点"
    if meaning=="nth_derivative":
        if len(nodes)!=2 or nodes[0].kind!="script" or nodes[1].kind!="delimited" or nodes[1].value!="()":
            raise ReadingReview("高阶导数标注与公式不匹配")
        base,sub,sup=nodes[0].children
        order=atoms(sup)
        if glyph(base) not in FUNCTIONS or sub.kind!="empty" or len(order)!=1 or order[0].kind!="delimited" or order[0].value!="()":
            raise ReadingReview("高阶导数的阶数不明确")
        return expression(base)+" 在 "+sequence(atoms(nodes[1].children[0]))+" 处的 "+sequence(atoms(order[0].children[0]))+" 阶导数"
    if meaning:
        raise ReadingReview("未知的已标注数学语义 "+str(meaning))
    return sequence(nodes)
