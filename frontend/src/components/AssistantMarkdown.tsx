import Markdown from "react-markdown";
import remarkGfm from "remark-gfm";

function normalizeAssistantMarkdown(text: string): string {
  let openFence: string | undefined;

  return text.split(/\r?\n/).map((line) => {
    const fence = /^ {0,3}(`{3,}|~{3,})(.*)$/.exec(line);
    if (openFence) {
      if (fence && fence[1][0] === openFence[0] && fence[1].length >= openFence.length && !fence[2].trim()) {
        openFence = undefined;
      }
      return line;
    }
    if (fence) {
      openFence = fence[1];
      return line;
    }

    return line
      .replace(/^(\s*)\\(#{1,6}|[-+*])[ \t]/, "$1$2 ")
      .replace(/^(\s*\d{1,9})\\([.)])(?=[ \t])/, "$1$2")
      .replace(/(`+)(?!`)(.*?)\1(?!`)|\\`([^`]+)\\`|\\\*\\\*(.+?)\\\*\\\*/g, (match, _ticks, _code, escapedCode, bold) => {
        if (escapedCode !== undefined) return `\`${escapedCode}\``;
        if (bold !== undefined) return `**${bold}**`;
        return match;
      });
  }).join("\n");
}

export function AssistantMarkdown({ text }: { text: string }) {
  return (
    <div className="message-text message-markdown">
      <Markdown remarkPlugins={[remarkGfm]} skipHtml>{normalizeAssistantMarkdown(text)}</Markdown>
    </div>
  );
}
