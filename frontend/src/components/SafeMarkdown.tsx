import ReactMarkdown, { defaultUrlTransform } from 'react-markdown';
import rehypeSanitize from 'rehype-sanitize';
import remarkGfm from 'remark-gfm';

export function SafeMarkdown({ content }: { content: string }) {
  return (
    <div className="markdown">
      <ReactMarkdown
        skipHtml
        remarkPlugins={[remarkGfm]}
        rehypePlugins={[rehypeSanitize]}
        urlTransform={(url) => {
          const safe = defaultUrlTransform(url);
          return /^https?:\/\//i.test(safe) || safe.startsWith('#') ? safe : undefined;
        }}
        components={{
          a: ({ href, children }) => href
            ? <a href={href} target="_blank" rel="noopener noreferrer">{children}</a>
            : <span>{children}</span>,
          // Model output must not trigger automatic requests to remote image hosts.
          img: ({ alt }) => <span className="image-placeholder">[이미지: {alt || '첨부'}]</span>,
        }}
      >
        {content}
      </ReactMarkdown>
    </div>
  );
}
