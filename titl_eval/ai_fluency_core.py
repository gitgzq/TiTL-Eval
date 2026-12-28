"""Selected definitions from https://github.com/Feloguarin/ai-fluency/blob/f9cf06eb278db763fa4065bb38c661ba624c0674/insight.py

Extracted verbatim before formatting. Only the Python standard library is needed.

MIT License

Copyright (c) 2026 Felipe Guarín

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
"""

import re

ARTIFACT_RE = re.compile(
    r"([\w./\-]+\.(py|js|ts|tsx|jsx|html|css|md|json|sh|ya?ml|toml|rs|go|java|cpp|c|rb|sql|php))"
    r"|((?:/[\w.\-]+){2,})"  # multi-segment paths (not bare /word or </tag>)
    r"|(`[^`]+`)"  # inline code / quoted token
    r"|(\b\w+\(\))",  # function() reference
    re.I,
)

CONSTRAINT_CUE = re.compile(
    r"\b(only|must|should|shouldn't|don't|do not|never|always|keep|ensure|instead of|"
    r"at most|at least|exactly|without|except|make sure|no more than|leave .* as is|"
    r"s[oó]lo(?!\s+(?:una\s+(?:duda|pregunta|cosa)|quiero\s+saber|para\s+saber|por\s+curiosidad|un\s+(?:momento|segundo)|dime)\b)|"
    r"solamente|[uú]nicamente|debe[ns]?|deber[ií]a[ns]?|"
    r"no\s+(?:toques?|tocar|rompas?|romper|cambies?|cambiar|modifiques?|modificar|borres?|borrar|elimines?|eliminar|uses?|usar|agregues?|agregar|hagas?|hacer|se\s+rompa)|"
    r"nunca|jam[aá]s|siempre|mant[eé]n|mantener|aseg[uú]rate|en\s+vez\s+de|en\s+lugar\s+de|"
    r"como\s+m[aá]ximo|al\s+menos|exactamente|"
    r"sin\s+(?:tocar|romper|cambiar|modificar|afectar|borrar|eliminar)|excepto|salvo|con\s+cuidado|"
    r"apenas|somente|deve[m]?|n[aã]o\s+(?:toque|mexa|quebre|altere|mude|remova|apague|use)|"
    r"garanta|certifique-se|no\s+m[aá]ximo|pelo\s+menos|sem\s+(?:tocar|quebrar|alterar|mudar))\b",
    re.I,
)

_DIRECTIVE_CONSTRAINT_RE = re.compile(
    r"\b(no\s+(?:toques?|tocar|rompas?|romper|cambies?|cambiar|modifiques?|modificar|borres?|borrar|elimines?|eliminar|se\s+rompa)|"
    r"aseg[uú]rate|n[aã]o\s+(?:toque|mexa|quebre|altere|mude|remova|apague)|garanta|certifique-se)\b",
    re.I,
)

INTENT_CUE = re.compile(
    r"\b(so that|because|the goal is|in order to|for the demo|for my|for the|so i can|so we can|"
    r"so it|i need|i want .* so|"
    r"para\s+que|el\s+objetivo\s+es|la\s+idea\s+es|con\s+el\s+fin\s+de|"
    r"para\s+(?:evitar|prevenir|poder|la\s+demo|el\s+deploy)|"
    r"as[ií]\s+(?:puedo|podemos|se\s+evita|no\s+se)|necesito\s+(?:que|un|una)|quiero\s+.*\s+para|"
    r"o\s+objetivo\s+[eé]|a\s+ideia\s+[eé]|para\s+evitar|preciso\s+que)\b",
    re.I,
)

_CAUSAL_PORQUE_RE = re.compile(r"\bporque\b", re.I)

_QUESTION_PORQUE_RE = re.compile(
    r"(?:^\s*¿|\?\s*$|\b(?:recu[eé]rdame|dime|expl[ií]came|sabes|por\s+qu[eé])\b.*\bporque\b)",
    re.I,
)

ACTION_VERB = re.compile(
    r"\b(add|create|build|make|implement|write|fix|change|update|refactor|remove|delete|run|"
    r"generate|set up|setup|install|deploy|edit|rename|move|clean|stitch|speed up|merge|split|"
    r"haz|hacer|crea|crear|agrega|agregar|a[nñ]ade|a[nñ]adir|implementa|implementar|escribe|escribir|"
    r"arregla|arreglar|corrige|corregir|cambia|cambiar|actualiza|actualizar|refactoriza|refactorizar|"
    r"elimina|eliminar|borra|borrar|quita|quitar|ejecuta|ejecutar|corre|correr|genera|generar|"
    r"configura|configurar|instala|instalar|despliega|desplegar|edita|editar|renombra|renombrar|"
    r"mueve|mover|limpia|limpiar|mergea|mergear|fusiona|fusionar|divide|dividir|revisa|revisar|"
    r"fa[cç]a|fazer|cria|criar|adiciona|adicionar|atualize|atualizar|remova|remover|exclua|excluir|"
    r"rode|rodar|conserta|consertar|corrija)\b",
    re.I,
)


def _is_action_prompt(text):
    return bool(ACTION_VERB.search(text))


def _has_constraint(text):
    return bool(
        CONSTRAINT_CUE.search(text)
        and (ACTION_VERB.search(text) or _DIRECTIVE_CONSTRAINT_RE.search(text))
    )


def _has_intent(text):
    if INTENT_CUE.search(text):
        return True
    return bool(_CAUSAL_PORQUE_RE.search(text) and not _QUESTION_PORQUE_RE.search(text))


_V2_GOAL_RE = re.compile(
    r"\b(?:explain|summarize|analy[sz]e|review|design|research|compare|draft|forecast|reply|teach|"
    r"expl[ií]ca(?:me)?|resume|analiza|dise[nñ]a|investiga|compara|redacta|responde|ense[nñ]a(?:me)?)\b",
    re.I,
)

_V2_PLAN_RE = re.compile(
    r"\b(?:plan first|plan (?:it )?before|(?:make|write|outline|share|show me) (?:a |the |your )?plan|"
    r"(?:discuss|talk through|propose) .{0,50} before (?:editing|coding|changing|implementing)|"
    r"(?:don't|do not) (?:edit|code|change|implement) yet|"
    r"planifica primero|plan antes|haz un plan|prop[oó]n un plan|primero (?:un plan|planifica)|"
    r"no (?:edites|cambies|implementes) todav[ií]a)\b",
    re.I,
)

_V2_RELAYED_RE = re.compile(
    r"^\s*(?:Another (?:Claude|AI) session sent a message|<agent-message\b|\[T3 Code: the agent\b|"
    r"Delegated task node:|The following is the Codex agent history\b|"
    r"(?:reply|respond|answer|responde|contesta)\s+(?:only\s+|solo\s+)?(?:with|con)\s+"
    r"(?:exactly|only|the word|la palabra|solo)?\s*:?\s*\S+[.!]?\s*$)",
    re.I,
)

_V2_REQUEST_MARK_RE = re.compile(r"^#{1,3}\s*My request:[ \t]*\n?", re.I | re.M)

_V2_DONE_CHECK_RE = re.compile(
    r"\b(?:acceptance criteria|definition of done|done (?:when|if|means)|success (?:means|criteria|looks like)|"
    r"(?:it'?s|it is|we'?re|you'?re) (?:done|finished) when|"
    r"(?:tests?|build|checks?|ci|lint|typecheck|suite|gates?)\s+(?:must |should |need to |all |still |stay |stays )?"
    r"(?:pass(?:es)?|be green|is green|are green|succeeds?|green)|"
    r"until (?:the )?(?:tests?|build|ci|checks?|it|everything)\s+(?:pass(?:es)?|is green|are green|works?|"
    r"succeeds?|compiles?|runs?)|"
    r"make sure\b.{0,80}?\b(?:works?|pass(?:es)?|runs?|loads?|opens?|shows?|returns?|compiles?|builds?|"
    r"renders?|matches?|safe|secure|correct|valid|green)\b|"
    r"(?:it|this|that|the [\w-]+(?: [\w-]+)?) (?:should|must|needs? to) (?:show|display|return|print|output|"
    r"render|open|load|pass|match|look like|work (?:with|on|in|when|offline)|"
    r"be (?:visible|green|under|below|at least|less than|more than|readable))|"
    r"expect(?:ed)? (?:output|result|behaviou?r|value)|expect\s*[\"“:]|"
    r"(?:verify|confirm)(?:\s*:|\s+(?:that|whether|it works|it still|everything|each|all|both|"
    r"the (?:fix|change|result|output|page|app|site|build|tests?|gates?|checks?|two|relay|install)\w*\b|"
    r"[\w.-]+ (?:still )?(?:works|passes|loads|runs|answers)))|"
    r"(?:check|prove|test) (?:that (?:it|the|everything|all|each|this|we|you|nothing|no)\b|it works|"
    r"the (?:fix|change|result|output|page|app|site)\b)|"
    r"(?:verify|confirm|check) (?:[\w-]+ ){1,4}that\b|confirm (?:you|you'?re|you are)\b|"
    r"(?:verify|confirm|prove|check|ensure|test)\b[^.\n]{0,60}?\b(?:still works|works|still holds|holds|"
    r"passes|still passes|loads|answers|is green|are green|succeeds|compiles)\b|"
    r"smoke (?:check|test)|regression (?:gate|check)|"
    r"(?:with|add|write|include|create) (?:a |the |new )?(?:regression |unit |end-to-end |e2e |integration )?"
    r"tests?\b(?! (?:file|folder)s?\b)|"
    r"test it (?:on|with|against|in|by)\b|"
    r"run (?:the |all )?(?:tests?|suite|build|lint|checks?)\b|"
    r"show me (?:the )?(?:output|test results|screenshot|diff)|take a screenshot|"
    r"se considera (?:listo|terminado)|(?:est[aá] )?(?:listo|terminado) cuando|criterios? de aceptaci[oó]n|"
    r"resultado esperado|(?:las |los )?(?:pruebas?|tests?|build)\s+(?:deben |tienen que |necesitan )?pas(?:ar|en)|"
    r"hasta que (?:pasen|funcione|compile|el build|las pruebas|los tests)|"
    r"aseg[uú]rate (?:de )?que\b.{0,80}?\b(?:funcione|pase|pasen|compile|cargue|abra|muestre|se vea|"
    r"sea (?:seguro|correcto|v[aá]lido))|"
    r"(?:debe|deber[ií]a|tiene que) (?:mostrar|devolver|imprimir|funcionar|abrir|cargar|pasar|decir)|"
    r"(?:verifica|comprueba|confirma|valida) (?:que|el resultado|los cambios|todo)\b|"
    r"prueba (?:que|el resultado)\b|pru[eé]balo|"
    r"(?:con|agrega|a[nñ]ade|escribe|crea) (?:una |unas |las |los )?(?:pruebas?|tests?)\b|"
    r"(?:corre|ejecuta) (?:los |las )?(?:tests?|pruebas)|"
    r"mu[eé]strame (?:la salida|el resultado|una captura))",
    re.I | re.S,
)

_V2_BRIEF_CONTEXT_RE = re.compile(
    r"https?://|<pasted_content\b|(?:^|\s)@[\w./~\"-]+|<image\b", re.I
)

_V2_CORRECTION_RE = re.compile(
    r"^\s*(?:no|nope|nah|nop)\b(?!\s+(?:problem|worries|rush|hay problema|te preocupes)\b)|"
    r"\b(?:that'?s|thats|this is|it'?s|its) (?:not (?:right|correct|what i|it\b|how|the one)|wrong|incorrect|broken)|"
    r"(?:^|[.!?]\s+)(?:wrong|incorrect)\b|\b(?:is|was|are|it'?s|that'?s|still|got (?:it|that)) (?:wrong|incorrect)\b|"
    r"\bwrong (?:file|one|place|page|colou?r|name|version|button|answer|link|order|size|path|repo|branch|folder)\b|"
    r"\b(?:not what i (?:asked|wanted|meant|said)|not quite|not like that)\b|"
    r"\byou (?:broke|removed|deleted|changed|forgot|missed|ignored|didn'?t|did not)\b|"
    r"\b(?:still|keeps?)\s+(?:broken|failing|fails|wrong|not|doesn'?t|isn'?t|the same|showing|shows|"
    r"happening|on the|crash\w*|stuck)\b|"
    r"\b(?:doesn'?t|does not|didn'?t|did not|isn'?t|is not|its not|it'?s not|still not|not)\s+"
    r"(?:work(?:ing|s)?|load(?:ing)?|open(?:ing)?|showing|changing|fixed|connect(?:ing)?|render(?:ing)?|"
    r"appear(?:ing)?|playing|running|starting|compil\w*|updat(?:ed|ing))\b|"
    r"\b(?:doesn'?t|does not|didn'?t|did not)\s+(?:change|show|fix|open|load|play|run|start|render\w*)\b|"
    r"\b(?:it'?s|its|is|see it|got|still|gets?) stuck\b|\bwhy are (?:we|you) (?:talking|doing|using|still)\b|"
    r"^\s*(?:but |no,? )?i (?:don'?t|do not) want\b|"
    r"^\s*(?:but |no,? )?(?:it|this|that) should (?:be|say|show|have|stay)\b|"
    r"\bnothing (?:happens|happened|changed|is happening|is showing|shows)\b|"
    r"\b(?:i )?(?:don'?t|do not|can'?t|cannot) see (?:it|the|any|anything)\b|"
    r"\bsame (?:error|issue|problem|result|thing)\b|"
    r"\b(?:revert|undo|roll ?back|put (?:it )?back|try again|start over|redo)\b|"
    r"\bgo back to (?:(?:the|how|what|your) )*(?:previous|last|old|original|before|it was|you had|version)|"
    r"\b(?:make|do|run|try|generate|search|redo|write) (?:it|this|that|them|the [\w-]+(?: [\w-]+)?) again\b|"
    r"\bnew search\b|\b(?:put|save|add|store) (?:it |this |that )?in(?:to)? (?:the |your )?memory\b|"
    r"\btoo (?:long|short|much|many|slow|fast|big|small|complex|complicated|wordy|dark|bright|loud|"
    r"generic|busy|technical)\b|"
    r"\bi (?:said|told you|asked (?:you|for)|meant|wanted (?:it|more|less|a|an|the|you|something))\b|"
    r"\bwhy did you\b|"
    r"\b(?:can'?t|cannot|won'?t|wont|isn'?t letting|is not letting|not letting me)\s+(?:me\s+)?(?:be\s+)?"
    r"(?:\w+ed|move|click|open|see|find|load|log ?in|connect|access|save|submit|play|hear|type|scroll|select)\b|"
    r"\b(?:it|this|that) (?:sounds|looks|feels|reads) (?:very |too |so |a bit |kind of |really )?"
    r"(?:ai|robotic|generic|off|weird|wrong|bad|cold|fake|cheap|boring|messy|cluttered|broken)\b|"
    r"(?:^|\n)\s*(?:Traceback \(most recent call last\)|Uncaught |\w*Error:|\w*Exception:|"
    r"npm ERR!|FAILED\b|zsh: command not found)|"
    r"^\s*no\s+(?:es|era|est[aá]|funciona|sirve|as[ií]|eso|digas|hagas|pongas|uses|cambies)\b|"
    r"\b(?:est[aá] mal|incorrecto|equivocad[oa]|eso no es|no es (?:lo que|as[ií]|eso))\b|"
    r"\bno (?:funciona|sirve|abre|carga|cambia|cambi[oó]|aparece|se ve|pasa nada|anda|conecta|muestra)\b|"
    r"\b(?:sigue|siguen)\s+(?:igual|fallando|sin|mal|roto|apareciendo|saliendo)\b|"
    r"\b(?:rompiste|se rompi[oó]|borraste|quitaste|olvidaste|no hiciste|te dije|te ped[ií])\b|"
    r"\b(?:revierte|deshaz|vuelve (?:a|al) (?:como estaba|estado|anterior|la versi[oó]n)|"
    r"intenta (?:de nuevo|otra vez)|int[eé]ntalo de nuevo|en vez de|en lugar de)\b|"
    r"\bdemasiado (?:largo|corto|lento|r[aá]pido|grande|peque[nñ]o|complejo|complicado|t[eé]cnico)\b|"
    r"\bno (?:me )?gusta\b|\bno veo\b",
    re.I | re.M,
)

_V2_FIX_NOUNS = (
    r"button|heading|header|footer|title|subtitle|field|colou?r|font|text|copy|function|method|class|line|"
    r"section|page|screen|chart|graph|table|label|link|image|photo|logo|menu|card|tab|modal|form|column|row|"
    r"paragraph|sentence|word|file|test|endpoint|query|slide|video|clip|audio|step|icon|background|layout|"
    r"margin|padding|width|height|size|spacing|email|script|command|name|date|number|price|camera|light|"
    r"app|site|website|repo|cv|resume|document|doc|pdf|folder|browser|tab|story|scene|version|"
    r"character|face|hair|eyes?|model|lyrics|voice|intro|ending|headline|list|bullet|banner|sidebar|nav\w*|"
    r"bot[oó]n|t[ií]tulo|encabezado|campo|fuente|texto|funci[oó]n|l[ií]nea|secci[oó]n|p[aá]gina|pantalla|"
    r"gr[aá]fic[oa]|tabla|enlace|imagen|foto|men[uú]|tarjeta|pesta[nñ]a|formulario|columna|fila|p[aá]rrafo|"
    r"frase|palabra|archivo|prueba|diapositiva|parte|paso|[ií]cono|fondo|correo|nombre|fecha|n[uú]mero|"
    r"documento|carpeta|navegador|sitio|computador|computadora|versi[oó]n|historia|escena|"
    r"precio|letra|voz|cara|pelo|ojos"
)

_V2_FIX_TARGET_RE = re.compile(
    r"[\"“'‘][^\"”'’\n]{2,80}[\"”'’]|"
    r"\b(?:the|this|that|these|those|its|my|your|el|la|los|las|este|esta|ese|esa|del|al|en|mi|tu|su)\s+"
    r"(?:[\w-]+\s+){0,2}(?:" + _V2_FIX_NOUNS + r")s?\b|"
    r"\b(?:line|step|item|slide|row|paso|l[ií]nea|diapositiva|fila)\s+#?\d+|#\d+\b",
    re.I,
)

_V2_FIX_CHANGE_RE = re.compile(
    r"\b(?:use|set|replace|restore|keep|move|change|make|rename|remove|delete|add|drop|switch|reduce|"
    r"increase|put|show|hide|align|center|shorten|simplify|split|merge|revert|undo|write|say|swap|"
    r"lower|raise|slow|speed up|limit|leave|only|convert|search|look (?:in|for|at)|start with|focus on)\s+\S|"
    r"\b(?:should|must|needs? to) (?:be|say|show|read|use|look|stay|have|go|open|match|start|end)\b|"
    r"\b(?:i want|i need|i'?d like) (?:it|them|the|this|that|to)\b|\binstead\b|\bgo back to\b|"
    r"\b(?:usa|pon|reemplaza|restaura|mant[eé]n|mueve|cambia|haz|hazlo|renombra|quita|elimina|borra|agrega|"
    r"a[nñ]ade|reduce|aumenta|muestra|oculta|centra|alinea|acorta|simplifica|divide|vuelve|escribe|deja|"
    r"convierte|busca|empieza con|enf[oó]cate en)\s+\S|"
    r"\b(?:debe(?:r[ií]a)? (?:ser|decir|mostrar|estar|tener)|quiero que|que sea|en vez de|en lugar de|sino)\b",
    re.I,
)


def _v2_human_text(text):
    """The person's own words in a typed message, or "" when another AI wrote it."""
    if not isinstance(text, str) or _V2_RELAYED_RE.match(text):
        return ""
    marks = list(_V2_REQUEST_MARK_RE.finditer(text))
    if marks:
        text = text[marks[-1].end() :]
    elif text.lstrip().startswith("<wake"):
        text = re.sub(r"<[^>]*>", " ", text)
    return text.strip()


_V2_FIX_RESET_RE = re.compile(
    r"\b(?:start over|start (?:a )?(?:fresh|new) (?:session|chat|conversation)|let'?s start fresh|"
    r"empieza de nuevo|empecemos de nuevo|(?:abre|inicia) una sesi[oó]n nueva)\b",
    re.I,
)

_V2_FIX_PUSHBACK_RE = re.compile(
    r"\s*(?:(?:please|pls|and|but|ok|okay)[,\s]+)?(?:(?:never|don'?t|do not|stop|quit) (?:use|using|add|adding|do|"
    r"doing|put|putting|write|writing|say|saying|change|changing|touch|touching|remove|removing)\b|"
    r"(?:nunca|no|deja de) (?:uses|usar|pongas|poner|escribas|escribir|digas|decir|cambies|cambiar|toques|"
    r"tocar|quites|quitar|agregues|agregar)\b)",
    re.I,
)

_V2_FIX_DIRECTIVE_RE = re.compile(
    r"(?:^|[.!?,;:\n]\s*|\b(?:please|pls|plz|porfa|por favor|let'?s|lets|can you|could you|just|and|then|now|"
    r"instead)\s+)"
    r"(?:use|set|replace|restore|keep|move|change|make|rename|remove|delete|add|drop|switch|reduce|increase|put|"
    r"show|hide|align|center|shorten|simplify|split|merge|revert|undo|write|swap|lower|raise|slow|limit|leave|"
    r"convert|search|start with|focus on|"
    r"usa|pon|reemplaza|restaura|mant[eé]n|mueve|cambia|haz|hazlo|renombra|quita|elimina|borra|agrega|a[nñ]ade|"
    r"reduce|aumenta|muestra|oculta|centra|alinea|acorta|simplifica|divide|vuelve|escribe|deja|convierte|busca)\b",
    re.I,
)

_V2_FIX_NEGATIVE_RE = re.compile(
    r"\b(?:never|don'?t|do not|stop|nunca|no) (?:use|using|add|adding|put|putting|write|writing|say|saying|"
    r"change|changing|touch|touching|remove|removing|uses|usar|pongas|escribas|digas|cambies|toques|quites|"
    r"agregues)\s+[^\s.,!?]",
    re.I,
)

_V2_FIX_CONTRAST_RE = re.compile(
    r"\b(?:sino|instead of|rather than|en vez de|en lugar de|not .{1,40}?\bbut|meant .{1,40}?\bnot)\b",
    re.I,
)


def _v2_own_words(text):
    """The part of a message the person wrote: pasted blocks and long quoted material removed."""
    text = re.sub(r"<pasted_content\b.*?(?:</pasted_content[^>]*>|$)", " ", text, flags=re.S)
    lead = re.match(r"([^\n:]{0,160}):\s*\S", text)
    if lead and len(text) > lead.end() + 200:
        return lead.group(1)
    return text[:600]


def _v2_correction(text, earlier):
    """Return None when ``text`` is not a correction, else whether it is an exact one.

    Exact means it names the target and the change wanted, or it is a deliberate reset
    after two corrections that did not land.
    """
    own = _v2_own_words(_v2_human_text(text))
    if not own.strip():
        return None
    reset = bool(_V2_FIX_RESET_RE.search(own))
    # A short "never/don't/stop doing X" right after the AI acted pushes back on what it did.
    pushback = len(_v2_words(own)) <= 40 and _V2_FIX_PUSHBACK_RE.match(own)
    if not (reset or pushback or _V2_CORRECTION_RE.search(own[:300])):
        return None
    if reset and len(earlier) >= 2:
        return True
    if _V2_FIX_CONTRAST_RE.search(own) or _V2_FIX_NEGATIVE_RE.search(own):
        return True
    # A specific instruction names its target and the change, or gives the change as a full instruction.
    if _V2_FIX_CHANGE_RE.search(own) and (ARTIFACT_RE.search(own) or _V2_FIX_TARGET_RE.search(own)):
        return True
    return bool(_V2_FIX_DIRECTIVE_RE.search(own) and len(_v2_words(own)) >= 6)


def _v2_brief_parts(text):
    return (
        bool(_is_action_prompt(text) or _V2_GOAL_RE.search(text)),
        bool(
            _has_constraint(text)
            or _has_intent(text)
            or ARTIFACT_RE.search(text)
            or _V2_BRIEF_CONTEXT_RE.search(text)
        ),
        bool(_V2_DONE_CHECK_RE.search(text)),
    )


_V2_STOP_WORDS = set(
    "a an and are at be do for in is it just me my of on or please should so that the this to "
    "was would you your de el en la las los me mi para por que se un una y puedes por favor".split()
)


def _v2_words(text):
    return [
        word for word in re.findall(r"[^\W\d_][\w-]*", text.lower()) if word not in _V2_STOP_WORDS
    ]
