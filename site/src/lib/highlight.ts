const KW =
  /^(const|let|var|function|return|if|else|for|while|await|async|import|from|export|new|true|false|null|undefined|curl|def|class|try|catch|throw|query|mutation|fragment|on|type|input|enum|scalar|interface)$/;

export interface Tok {
  cls: string | null;
  text: string;
}

const RE =
  /(\/\/.*$|#.*$)|("(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*')(\s*:)?|(-?\b\d+(?:\.\d+)?\b)|(\b[A-Za-z_$][\w$]*\b)(\s*\()?|([{}\[\](),;:]|-{1,2}[A-Za-z][\w-]*)|(\s+|.)/g;

export function highlightLine(line: string): Tok[] {
  const out: Tok[] = [];
  const re = new RegExp(RE.source, "g");
  let m: RegExpExecArray | null;
  while ((m = re.exec(line))) {
    if (m[1]) out.push({ cls: "crew-tok-comment", text: m[1] });
    else if (m[2]) {
      out.push({ cls: m[3] ? "crew-tok-property" : "crew-tok-string", text: m[2] });
      if (m[3]) out.push({ cls: "crew-tok-punctuation", text: m[3] });
    } else if (m[4]) out.push({ cls: "crew-tok-number", text: m[4] });
    else if (m[5]) {
      const word = m[5];
      const call = Boolean(m[6]);
      out.push({
        cls: KW.test(word) ? "crew-tok-keyword" : call ? "crew-tok-function" : null,
        text: word,
      });
      if (m[6]) out.push({ cls: "crew-tok-punctuation", text: m[6] });
    } else if (m[7]) {
      out.push({
        cls: /^-/.test(m[7]) ? "crew-tok-keyword" : "crew-tok-punctuation",
        text: m[7],
      });
    } else out.push({ cls: null, text: m[8] });
  }
  if (!out.length) out.push({ cls: null, text: line });
  return out;
}

export function highlight(code: string): Tok[][] {
  return String(code).replace(/\n$/, "").split("\n").map(highlightLine);
}
