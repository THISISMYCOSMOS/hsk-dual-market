import Markdown from "react-markdown";
import remarkGfm from "remark-gfm";
import remarkMath from "remark-math";
import rehypeKatex from "rehype-katex";
import "katex/dist/katex.min.css";

export default function AssistantMarkdown({ text }: { text: string }) {
  return <div className="assistant-markdown" dir="auto">
    <Markdown
      skipHtml
      disallowedElements={["img"]}
      remarkPlugins={[remarkGfm, remarkMath]}
      rehypePlugins={[[rehypeKatex, { trust: false }]]}
    >{text}</Markdown>
  </div>;
}
