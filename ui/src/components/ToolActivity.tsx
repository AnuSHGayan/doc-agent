import { toolLabel } from "../format";
import type { ToolCall } from "../hooks/useChatStream";

const STATUS: Record<ToolCall["status"], { icon: string; text: string }> = {
  running: { icon: "…", text: "in progress" },
  ok: { icon: "✓", text: "done" },
  failed: { icon: "✗", text: "failed" },
};

/** The tools the agent used during a reply, with their outcome. */
export function ToolActivity({ tools }: { tools: ToolCall[] }) {
  if (tools.length === 0) return null;
  return (
    <ul className="tools" aria-label="Agent actions">
      {tools.map((tool) => {
        const status = STATUS[tool.status];
        return (
          <li key={tool.id} className={`tool tool--${tool.status}`}>
            <span className="tool__icon" aria-hidden="true">
              {status.icon}
            </span>
            <span className="tool__label">{toolLabel(tool.name)}</span>
            <span className="visually-hidden">{status.text}</span>
            {tool.summary && <span className="tool__summary">{tool.summary}</span>}
          </li>
        );
      })}
    </ul>
  );
}
