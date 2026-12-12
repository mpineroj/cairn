import Markdown from 'react-markdown';
import remarkGfm from 'remark-gfm';

export default function MarkdownOutput({ text }: { text: string }) {
  return <div className="signal-markdown" aria-label="Proposed rubric">
    <Markdown remarkPlugins={[remarkGfm]} skipHtml disallowedElements={['img']}
      components={{ table: ({ children }) => <div className="signal-table-scroll" role="region" aria-label="Rubric table" tabIndex={0}><table>{children}</table></div> }}>
      {text}
    </Markdown>
  </div>;
}
