import { createElement } from 'react';
import type { ReactNode } from 'react';

const allowed = new Set(['h1', 'h2', 'h3', 'p', 'ul', 'li', 'strong', 'em', 'br']);

function renderNode(node: ChildNode, key: number): ReactNode {
  if (node.nodeType === Node.TEXT_NODE) return node.textContent;
  if (!(node instanceof Element)) return null;
  const tag = node.tagName.toLowerCase();
  if (!allowed.has(tag)) return node.textContent;
  return createElement(tag, { key }, ...Array.from(node.childNodes, renderNode));
}

export function ResumeDocument({ html, text }: { html?: string; text: string }) {
  if (!html) return <>{text.split(/\n\s*\n/).map((paragraph, i) => <p className="prose" key={i}>{paragraph}</p>)}</>;
  const body = new DOMParser().parseFromString(html, 'text/html').body;
  return <><div className="resume-document">{Array.from(body.childNodes, renderNode)}</div>
    <details className="resume-full-text"><summary>View complete extracted text</summary><pre>{text}</pre></details></>;
}
