import { useLayoutEffect, useRef } from "react";
import { cn } from "@/lib/utils";

const SEGMENTER = new Intl.Segmenter();

interface MiddleTruncateProps {
  text: string;
  /** Characters always kept at the end of the string. */
  tail?: number;
  className?: string;
}

/** Publish the tail's rendered width so the head can leave room for it. */
function useTailWidth(wrapper: React.RefObject<HTMLSpanElement | null>, split: boolean) {
  const tailRef = useRef<HTMLSpanElement>(null);
  useLayoutEffect(() => {
    const tail = tailRef.current;
    if (!split || !tail || typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(() => {
      wrapper.current?.style.setProperty("--mt-tail", `${tail.getBoundingClientRect().width}px`);
    });
    observer.observe(tail);
    return () => observer.disconnect();
  }, [wrapper, split]);
  return tailRef;
}

/** Single-line text that, when too wide, elides its middle instead of its end. */
export function MiddleTruncate({ text, tail = 8, className }: MiddleTruncateProps) {
  const wrapperRef = useRef<HTMLSpanElement>(null);
  const chars = Array.from(SEGMENTER.segment(text), (s) => s.segment);
  const split = chars.length > tail;
  const tailRef = useTailWidth(wrapperRef, split);
  if (!split) {
    return <span className={cn("block min-w-0 truncate", className)}>{text}</span>;
  }
  return (
    <span
      ref={wrapperRef}
      className={cn("relative block min-w-0 overflow-hidden whitespace-pre", className)}
      title={text}
    >
      <span className="sr-only select-none">{text}</span>
      <span
        aria-hidden="true"
        className="inline-block overflow-hidden text-ellipsis whitespace-pre align-top"
        style={{ maxWidth: `calc(100% - var(--mt-tail, ${tail}ch))` }}
      >
        {chars.slice(0, -tail).join("")}
      </span>
      <span ref={tailRef} aria-hidden="true">
        {chars.slice(-tail).join("")}
      </span>
    </span>
  );
}
