import React, { useEffect, useRef, useState } from "react";

const VIDEO_SOURCES = [
  "https://assets.mixkit.co/videos/preview/mixkit-abstract-technology-network-connections-27611-large.mp4",
  "https://assets.mixkit.co/videos/preview/mixkit-digital-animation-of-blue-and-white-dots-18345-large.mp4",
];

const STATE_THEMES = {
  healthy: {
    nodeColor: "rgba(52, 211, 153, 0.35)",
    lineColor: "rgba(148, 163, 184, 0.14)",
    pulseColor: "rgba(52, 211, 153, 0.20)",
    streamColor: "rgba(52, 211, 153, 0.18)",
    speed: 0.4,
    showPulses: false,
  },
  degraded: {
    nodeColor: "rgba(251, 191, 36, 0.45)",
    lineColor: "rgba(251, 191, 36, 0.18)",
    pulseColor: "rgba(251, 191, 36, 0.28)",
    streamColor: "rgba(251, 191, 36, 0.22)",
    speed: 0.85,
    showPulses: true,
  },
  critical: {
    nodeColor: "rgba(251, 113, 133, 0.50)",
    lineColor: "rgba(251, 113, 133, 0.22)",
    pulseColor: "rgba(251, 113, 133, 0.32)",
    streamColor: "rgba(251, 113, 133, 0.25)",
    speed: 1.35,
    showPulses: true,
  },
};

export default function ReactiveBackground({ systemState = "healthy" }) {
  const canvasRef = useRef(null);
  const stateRef = useRef(systemState);
  const [videoIdx, setVideoIdx] = useState(0);
  const [videoFailed, setVideoFailed] = useState(false);

  useEffect(() => {
    stateRef.current = systemState;
  }, [systemState]);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return undefined;
    const ctx = canvas.getContext("2d");
    if (!ctx) return undefined;

    let animationFrameId = null;
    let width = window.innerWidth;
    let height = window.innerHeight;
    const dpr = Math.min(window.devicePixelRatio || 1, 2);

    const resize = () => {
      width = window.innerWidth;
      height = window.innerHeight;
      canvas.width = Math.floor(width * dpr);
      canvas.height = Math.floor(height * dpr);
      canvas.style.width = `${width}px`;
      canvas.style.height = `${height}px`;
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    };

    resize();
    window.addEventListener("resize", resize);

    const nodeCount = Math.min(44, Math.max(22, Math.floor((width * height) / 36000)));
    const nodes = Array.from({ length: nodeCount }, () => ({
      x: Math.random() * width,
      y: Math.random() * height,
      vx: (Math.random() - 0.5) * 1.15,
      vy: (Math.random() - 0.5) * 1.15,
      radius: 1.8 + Math.random() * 2.0,
      phase: Math.random() * Math.PI * 2,
    }));

    // Horizontal telemetry data-stream packets
    const streams = Array.from({ length: 14 }, (_, idx) => ({
      x: Math.random() * width,
      y: ((idx + 0.5) / 14) * height,
      len: 45 + Math.random() * 90,
      speed: 1.1 + Math.random() * 1.8,
    }));

    const maxLinkDistance = 150;

    const render = (timeMs) => {
      const theme = STATE_THEMES[stateRef.current] || STATE_THEMES.healthy;
      const t = timeMs * 0.0025;

      ctx.clearRect(0, 0, width, height);

      // Draw subtle horizontal telemetry streams
      ctx.lineWidth = 1;
      ctx.strokeStyle = theme.streamColor;
      for (let i = 0; i < streams.length; i += 1) {
        const s = streams[i];
        s.x += s.speed * (0.6 + theme.speed);
        if (s.x - s.len > width) {
          s.x = -s.len;
        }
        ctx.beginPath();
        ctx.moveTo(s.x - s.len, s.y);
        ctx.lineTo(s.x, s.y);
        ctx.stroke();
      }

      for (let i = 0; i < nodes.length; i += 1) {
        const node = nodes[i];
        node.x += node.vx * theme.speed;
        node.y += node.vy * theme.speed;

        if (node.x < 0 || node.x > width) node.vx *= -1;
        if (node.y < 0 || node.y > height) node.vy *= -1;
        node.x = Math.max(0, Math.min(width, node.x));
        node.y = Math.max(0, Math.min(height, node.y));
      }

      // Draw topology mesh lines
      ctx.lineWidth = 1;
      for (let i = 0; i < nodes.length; i += 1) {
        for (let j = i + 1; j < nodes.length; j += 1) {
          const dx = nodes[i].x - nodes[j].x;
          const dy = nodes[i].y - nodes[j].y;
          const dist = Math.hypot(dx, dy);
          if (dist < maxLinkDistance) {
            ctx.strokeStyle = theme.lineColor;
            ctx.globalAlpha = 1 - dist / maxLinkDistance;
            ctx.beginPath();
            ctx.moveTo(nodes[i].x, nodes[i].y);
            ctx.lineTo(nodes[j].x, nodes[j].y);
            ctx.stroke();
          }
        }
      }

      ctx.globalAlpha = 1;

      // Draw topology nodes and optional pulse rings
      for (let i = 0; i < nodes.length; i += 1) {
        const node = nodes[i];

        if (theme.showPulses && i % 3 === 0) {
          const pulseWave = (Math.sin(t * 2.2 + node.phase) + 1) * 0.5;
          const ringRadius = node.radius + 4 + pulseWave * 10;
          ctx.strokeStyle = theme.pulseColor;
          ctx.lineWidth = 1.25;
          ctx.beginPath();
          ctx.arc(node.x, node.y, ringRadius, 0, Math.PI * 2);
          ctx.stroke();
        }

        ctx.fillStyle = theme.nodeColor;
        ctx.beginPath();
        ctx.arc(node.x, node.y, node.radius, 0, Math.PI * 2);
        ctx.fill();
      }

      animationFrameId = window.requestAnimationFrame(render);
    };

    animationFrameId = window.requestAnimationFrame(render);

    return () => {
      window.removeEventListener("resize", resize);
      if (animationFrameId !== null) {
        window.cancelAnimationFrame(animationFrameId);
      }
    };
  }, []);

  return (
    <div aria-hidden="true" className="pointer-events-none fixed inset-0 -z-20 overflow-hidden bg-[#090d14]">
      {!videoFailed && (
        <video
          key={VIDEO_SOURCES[videoIdx]}
          autoPlay
          loop
          muted
          playsInline
          onError={() => {
            if (videoIdx + 1 < VIDEO_SOURCES.length) {
              setVideoIdx((prev) => prev + 1);
            } else {
              setVideoFailed(true);
            }
          }}
          className="fixed inset-0 -z-20 h-full w-full object-cover opacity-45"
        >
          <source src={VIDEO_SOURCES[videoIdx]} type="video/mp4" />
        </video>
      )}
      <div className="fixed inset-0 -z-10 bg-gradient-to-b from-[#090d14]/65 via-[#090d14]/55 to-[#090d14]/80" />
      <canvas
        ref={canvasRef}
        className="pointer-events-none fixed inset-0 -z-10"
      />
    </div>
  );
}
