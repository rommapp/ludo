// Whole words only: "ps3" is not in "cps3", nor "ps2" in "cps2".
export function hasWord(text: string, word: string): boolean {
  const alnum = /[a-z0-9]/;
  for (let i = text.indexOf(word); i >= 0; i = text.indexOf(word, i + 1)) {
    if (!alnum.test(text[i - 1] || "") && !alnum.test(text[i + word.length] || "")) return true;
  }
  return false;
}
