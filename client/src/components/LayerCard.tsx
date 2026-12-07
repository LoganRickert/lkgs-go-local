import { useEffect, useRef, useState } from "react";
import type { Layer } from "../api";
import { loadLayerFonts, type LayerFontChoice } from "../layerDraw";

type Props = {
  layer: Layer;
  active: boolean;
  onChange: (patch: Partial<Layer>) => void;
  onActive: () => void;
  onRemove: () => void;
};

export function LayerCard({ layer, active, onChange, onActive, onRemove }: Props) {
  const [fonts, setFonts] = useState<LayerFontChoice[]>([]);
  useEffect(() => {
    loadLayerFonts().then(setFonts).catch(() => undefined);
  }, []);
  const name = layer.kind === "text" ? "Text" : "Box";
  const color = /^#[0-9a-fA-F]{6}$/.test(layer.color) ? layer.color : "#000000";
  return (
    <div className={active ? "card layer-card active" : "card layer-card"}>
      <div className="layer-title">
        <h3>{name}</h3>
        <button type="button" className="secondary" title={`Select this ${name.toLowerCase()} so it can be dragged on the preview.`} aria-pressed={active} aria-label={`Move ${name}`} onClick={onActive}>
          Move
        </button>
      </div>
      <div className="fields">
        {layer.kind === "text" && (
          <label>
            Text
            <textarea className="layer-text" rows={3} value={layer.text} onChange={(event) => onChange({ text: event.target.value })} />
          </label>
        )}
        <label>
          Color
          <input type="color" value={color} onChange={(event) => onChange({ color: event.target.value })} />
        </label>
        {layer.kind === "text" && (
          <>
            <label>
              Font
              <select value={fonts.some((item) => item.id === layer.font) ? layer.font : "dejavu-sans"} onChange={(event) => onChange({ font: event.target.value })}>
                {(fonts.length ? fonts : [{ id: "dejavu-sans", label: "DejaVu Sans" }]).map((item) => (
                  <option key={item.id} value={item.id}>{item.label}</option>
                ))}
              </select>
            </label>
            <label>
              <span className="label-row"><span>Text Size</span><span className="muted">{layer.font_size.toFixed(2)}</span></span>
              <input type="range" min={0.02} max={0.4} step={0.01} value={layer.font_size} onChange={(event) => onChange({ font_size: Number(event.target.value) })} />
            </label>
            <div className="align-row" role="group" aria-label="Alignment">
              <button type="button" className="secondary" title="Align the text to the left." aria-pressed={layer.align === "left"} onClick={() => onChange({ align: "left" })}>Left</button>
              <button type="button" className="secondary" title="Align the text to the center." aria-pressed={layer.align === "center"} onClick={() => onChange({ align: "center" })}>Middle</button>
              <button type="button" className="secondary" title="Align the text to the right." aria-pressed={layer.align === "right"} onClick={() => onChange({ align: "right" })}>Right</button>
            </div>
            <div className="checks-row">
              <label className="checks">
                <input type="checkbox" checked={layer.bold} onChange={(event) => onChange({ bold: event.target.checked })} />
                Bold
              </label>
              <label className="checks">
                <input type="checkbox" checked={layer.italic} onChange={(event) => onChange({ italic: event.target.checked })} />
                Italic
              </label>
            </div>
          </>
        )}
        <div className="layer-grid">
          <FractionField label="X" value={layer.x} min={0} max={1} onCommit={(x) => onChange({ x })} />
          <FractionField label="Y" value={layer.y} min={0} max={1} onCommit={(y) => onChange({ y })} />
          <FractionField label="Width" value={layer.w} min={0.05} max={1} onCommit={(w) => onChange({ w })} />
          <FractionField label="Height" value={layer.h} min={0.05} max={1} onCommit={(h) => onChange({ h })} />
        </div>
        {layer.kind === "rect" && (
          <label>
            <span className="label-row"><span>Corner Radius</span><span className="muted">{Math.round(layer.radius * 200)}%</span></span>
            <input type="range" min={0} max={0.5} step={0.01} value={layer.radius} onChange={(event) => onChange({ radius: Number(event.target.value) })} />
          </label>
        )}
        <label>
          <span className="label-row"><span>Rotation</span><span className="muted">{Math.round(layer.rotation || 0)}°</span></span>
          <input type="range" min={0} max={360} step={1} value={layer.rotation || 0} onChange={(event) => onChange({ rotation: Number(event.target.value) })} />
        </label>
        <label>
          <span className="label-row"><span>Opacity</span><span className="muted">{layer.opacity.toFixed(2)}</span></span>
          <input type="range" min={0} max={1} step={0.01} value={layer.opacity} onChange={(event) => onChange({ opacity: Number(event.target.value) })} />
        </label>
        <label>
          <span className="label-row"><span>Depth</span><span className="muted">{layer.depth.toFixed(2)}</span></span>
          <input type="range" min={0} max={1} step={0.01} value={layer.depth} onChange={(event) => onChange({ depth: Number(event.target.value) })} />
        </label>
        <label className="checks">
          <input type="checkbox" checked={layer.sliced} onChange={(event) => onChange({ sliced: event.target.checked })} />
          Sliced In
        </label>
        <label className="checks">
          <input type="checkbox" checked={layer.enabled} onChange={(event) => onChange({ enabled: event.target.checked })} />
          Enabled
        </label>
        <button type="button" className="secondary" title={`Remove this ${name.toLowerCase()} layer.`} onClick={onRemove}>
          Remove {name}
        </button>
      </div>
    </div>
  );
}

function FractionField({
  label,
  value,
  min,
  max,
  onCommit,
}: {
  label: string;
  value: number;
  min: number;
  max: number;
  onCommit: (value: number) => void;
}) {
  const [text, setText] = useState(() => String(round2(value)));
  const focused = useRef(false);

  useEffect(() => {
    if (!focused.current) setText(String(round2(value)));
  }, [value]);

  return (
    <label>
      {label}
      <input
        type="text"
        inputMode="decimal"
        value={text}
        onFocus={() => {
          focused.current = true;
        }}
        onChange={(event) => {
          const next = event.target.value;
          setText(next);
          const parsed = Number(next);
          if (next.trim() !== "" && Number.isFinite(parsed) && parsed >= min && parsed <= max) onCommit(round2(parsed));
        }}
        onBlur={(event) => {
          focused.current = false;
          const next = event.target.value;
          const parsed = Number(next);
          if (next.trim() === "" || !Number.isFinite(parsed)) {
            setText(String(round2(value)));
            return;
          }
          const clamped = Math.min(Math.max(round2(parsed), min), max);
          onCommit(clamped);
          setText(String(clamped));
        }}
      />
    </label>
  );
}

function round2(value: number): number {
  return Math.round(value * 100) / 100;
}
