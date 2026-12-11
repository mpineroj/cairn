import { expect, it } from 'vitest';
import { criterionSuggestion } from './optimization';

it('extracts the full proposed instruction for the requested criterion ID', () => {
  const markdown = `| Criterion (ID and name) | Before: full instruction | After: full instruction | Explanation of changes | Supporting evidence | Strictness (before → after) |
| --- | --- | --- | --- | --- | --- |
| deployment — Production Python | Old rule | Require production use \\| deployment evidence.<br>Exclude coursework alone. | Clarified threshold | item-1 | Yes → Yes |
| research — Research | Prior rule | Research proposal. | Changed | item-2 | Yes → Yes |`;
  expect(criterionSuggestion(markdown, 'deployment')).toBe('Require production use | deployment evidence.\nExclude coursework alone.');
  expect(criterionSuggestion(markdown, 'research')).toBe('Research proposal.');
  expect(criterionSuggestion(markdown, 'missing')).toBeNull();
});
