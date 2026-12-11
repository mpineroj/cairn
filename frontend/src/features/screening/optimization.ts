// Direct refinement returns one Markdown table row per criterion. Keep escaped pipes
// inside cells so a criterion can be matched by its stable ID.
function tableCells(line: string): string[] {
  const cells: string[] = [];
  let cell = '';
  for (let i = 0; i < line.length; i++) {
    if (line[i] === '\\' && line[i + 1] === '|') { cell += '|'; i++; }
    else if (line[i] === '|') { cells.push(cell.trim()); cell = ''; }
    else cell += line[i];
  }
  cells.push(cell.trim());
  return cells.slice(cells[0] === '' ? 1 : 0, cells.at(-1) === '' ? -1 : undefined);
}

export function criterionSuggestion(markdown: string, criterionId: string): string | null {
  for (const line of markdown.split(/\r?\n/)) {
    if (!line.trim().startsWith('|')) continue;
    const cells = tableCells(line);
    if (cells.length !== 6 || !cells[0].includes(criterionId)) continue;
    const instruction = cells[2].replace(/<br\s*\/?\s*>/gi, '\n').trim();
    if (!instruction || instruction === 'Not present' || instruction === 'unchanged' || instruction.includes('...')) return null;
    return instruction;
  }
  return null;
}
