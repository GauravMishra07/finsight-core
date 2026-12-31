import { CircleAlert } from "lucide-react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { useContext } from "react";
import { Cite, CiteContext } from "./Cite";
import { CITE, linkMarkers } from "@/lib/citations";
import { markFigures, UNTRACED } from "@/lib/finance";

export default function Markdown({ children, highlight }: { children: string | null | undefined; highlight?: string[] }) {
  const { sources } = useContext(CiteContext);
  const text = linkMarkers(children || "_Not available._", sources ?? {});
  return (
    <div className="md">
      <ReactMarkdown
        remarkPlugins={[remarkGfm]}
        components={{
          a: ({ href, children: inner, ...rest }) =>
            href?.startsWith(CITE) ? <Cite id={href.slice(CITE.length)} /> : href === UNTRACED ? (
              <mark
                className="untraced inline-flex items-baseline gap-0.5 rounded bg-warn/25 px-0.5 text-ink print:bg-transparent"
                title="The critic couldn't trace this figure to the SEC data or the analysts' notes"
              >
                <CircleAlert size={12} className="self-center print:hidden" aria-hidden />
                {inner}
                <span className="sr-only"> (couldn&apos;t be traced to the data)</span>
              </mark>
            ) : (
              <a href={href} {...rest}>{inner}</a>
            ),
        }}
      >
        {highlight?.length ? markFigures(text, highlight) : text}
      </ReactMarkdown>
    </div>
  );
}
