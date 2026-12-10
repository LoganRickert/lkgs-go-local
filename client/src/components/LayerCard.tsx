import { useEffect, useId, useRef, useState, type ReactNode } from "react";
import type { Layer } from "../api";
import { FIELD_LABELS, layerTitle } from "../keyframes";
import { loadLayerFonts, loadLayerImage, matchedImageBox, peekLayerImage, type LayerFontChoice } from "../layerDraw";

type Props = {
  layer: Layer;
  active: boolean;
  onChange: (patch: Partial<Layer>) => void;
  onActive: () => void;
  onRemove: () => void;
  onReplace: (file: File) => Promise<void> | void;
  fieldSet?: (name: string) => boolean;
  onClearField?: (name: string) => void;
};

export function LayerCard({ layer, active, onChange, onActive, onRemove, onReplace, fieldSet, onClearField }: Props) {
  const [fonts, setFonts] = useState<LayerFontChoice[]>([]);
  useEffect(() => {
    loadLayerFonts().then(setFonts).catch(() => undefined);
  }, []);
  const [open, setOpen] = useState(true);
  const [replacing, setReplacing] = useState(false);
  const replaceRef = useRef<HTMLInputElement>(null);
  const fieldsId = useId();
  const name = layerTitle(layer);
  const color = /^#[0-9a-fA-F]{6}$/.test(layer.color) ? layer.color : "#000000";
  const keyed = Boolean(onClearField);
  const set = (field: string) => Boolean(keyed && fieldSet?.(field));
  const clear = (field: string) => onClearField?.(field);
  return (
    <div className={active ? "card layer-card active" : "card layer-card"}>
      <div className={open ? "layer-title" : "layer-title collapsed"}>
        <h3>{name}</h3>
        <div className="layer-title-actions">
          <button type="button" className="secondary" title={`Select this ${name.toLowerCase()} so it can be dragged on the preview.`} aria-pressed={active} aria-label={`Move ${name}`} onClick={onActive}>
            Move
          </button>
          <button
            type="button"
            className="secondary"
            title={open ? `Hide the ${name.toLowerCase()} controls.` : `Show the ${name.toLowerCase()} controls.`}
            aria-expanded={open}
            aria-controls={fieldsId}
            aria-label={open ? `Collapse ${name}` : `Expand ${name}`}
            onClick={() => setOpen((value) => !value)}
          >
            {open ? "Collapse" : "Expand"}
          </button>
        </div>
      </div>
      {open && <div className="fields" id={fieldsId}>
        {layer.kind === "image" && (
          <>
            {layer.image_url ? <img className="layer-preview" src={layer.image_url} alt="Chosen image" /> : <p className="muted">Choose a JPEG or PNG.</p>}
            <Keyed enabled={keyed} active={set("fit")} label={FIELD_LABELS.fit} onClear={() => clear("fit")}>
              {keyed && <span className="label-row"><span>{FIELD_LABELS.fit}</span></span>}
              <div className="checks-row" role="group" aria-label="Image Fit">
                <button type="button" className="secondary" title="Fit the whole image inside the box." aria-pressed={layer.fit !== "cover"} onClick={() => onChange({ fit: "contain" })}>Fit</button>
                <button type="button" className="secondary" title="Fill the box and crop the image." aria-pressed={layer.fit === "cover"} onClick={() => onChange({ fit: "cover" })}>Fill</button>
              </div>
            </Keyed>
            <button
              type="button"
              className="secondary"
              title="Set the box to the image shape."
              onClick={() => {
                const src = layer.image_url;
                if (!src) return;
                const apply = (picture: HTMLImageElement) => {
                  onChange(matchedImageBox(picture.naturalWidth, picture.naturalHeight, layer.x, layer.y, layer.h));
                };
                const known = peekLayerImage(src);
                if (known) apply(known);
                else void loadLayerImage(src).then((picture) => {
                  if (picture) apply(picture);
                });
              }}
            >
              Match Shape
            </button>
            <input
              ref={replaceRef}
              className="sr-only"
              type="file"
              accept="image/jpeg,image/png,.jpg,.jpeg,.png"
              aria-label="Replace Image File"
              onChange={(event) => {
                const file = event.target.files?.[0];
                event.target.value = "";
                if (!file) return;
                setReplacing(true);
                void Promise.resolve(onReplace(file)).finally(() => setReplacing(false));
              }}
            />
            <button type="button" className="secondary" title="Choose a different JPEG or PNG." disabled={replacing} onClick={() => replaceRef.current?.click()}>
              {replacing ? "Replacing Image" : "Replace Image"}
            </button>
          </>
        )}
        {layer.kind === "text" && (
          <Keyed enabled={keyed} active={set("text")} label={FIELD_LABELS.text} onClear={() => clear("text")}>
            <label>
              Text
              <textarea className="layer-text" rows={3} value={layer.text} onChange={(event) => onChange({ text: event.target.value })} />
            </label>
          </Keyed>
        )}
        {layer.kind !== "image" && (
          <Keyed enabled={keyed} active={set("color")} label={FIELD_LABELS.color} onClear={() => clear("color")}>
            <label>
              Color
              <input type="color" value={color} onChange={(event) => onChange({ color: event.target.value })} />
            </label>
          </Keyed>
        )}
        {layer.kind === "text" && (
          <>
            <Keyed enabled={keyed} active={set("font")} label={FIELD_LABELS.font} onClear={() => clear("font")}>
              <label>
                Font
                <select value={fonts.some((item) => item.id === layer.font) ? layer.font : "dejavu-sans"} onChange={(event) => onChange({ font: event.target.value })}>
                  {(fonts.length ? fonts : [{ id: "dejavu-sans", label: "DejaVu Sans" }]).map((item) => (
                    <option key={item.id} value={item.id}>{item.label}</option>
                  ))}
                </select>
              </label>
            </Keyed>
            <Keyed enabled={keyed} active={set("font_size")} label={FIELD_LABELS.font_size} onClear={() => clear("font_size")}>
              <label>
                <span className="label-row"><span>Text Size</span><span className="muted">{layer.font_size.toFixed(2)}</span></span>
                <input type="range" min={0.02} max={0.4} step={0.01} value={layer.font_size} onChange={(event) => onChange({ font_size: Number(event.target.value) })} />
              </label>
            </Keyed>
            <div className="align-stack">
              <Keyed enabled={keyed} active={set("align")} label={FIELD_LABELS.align} onClear={() => clear("align")}>
                {keyed && <span className="label-row"><span>{FIELD_LABELS.align}</span></span>}
                <div className="align-row" role="group" aria-label="Alignment">
                <button type="button" className="secondary" title="Align the text to the left." aria-label="Align Left" aria-pressed={layer.align === "left"} onClick={() => onChange({ align: "left" })}>Left</button>
                <button type="button" className="secondary" title="Align the text to the center." aria-label="Align Middle" aria-pressed={layer.align === "center"} onClick={() => onChange({ align: "center" })}>Middle</button>
                <button type="button" className="secondary" title="Align the text to the right." aria-label="Align Right" aria-pressed={layer.align === "right"} onClick={() => onChange({ align: "right" })}>Right</button>
                </div>
              </Keyed>
              <Keyed enabled={keyed} active={set("valign")} label={FIELD_LABELS.valign} onClear={() => clear("valign")}>
                {keyed && <span className="label-row"><span>{FIELD_LABELS.valign}</span></span>}
                <div className="align-row" role="group" aria-label="Vertical Alignment">
                <button type="button" className="secondary" title="Align the text to the top of the box." aria-label="Align Top" aria-pressed={layer.valign !== "middle" && layer.valign !== "bottom"} onClick={() => onChange({ valign: "top" })}>Top</button>
                <button type="button" className="secondary" title="Align the text to the middle of the box." aria-label="Align Vertical Middle" aria-pressed={layer.valign === "middle"} onClick={() => onChange({ valign: "middle" })}>Middle</button>
                <button type="button" className="secondary" title="Align the text to the bottom of the box." aria-label="Align Bottom" aria-pressed={layer.valign === "bottom"} onClick={() => onChange({ valign: "bottom" })}>Bottom</button>
                </div>
              </Keyed>
            </div>
            <div className="checks-row">
              <Keyed enabled={keyed} active={set("bold")} label={FIELD_LABELS.bold} onClear={() => clear("bold")}>
                <label className="checks">
                  <input type="checkbox" checked={layer.bold} onChange={(event) => onChange({ bold: event.target.checked })} />
                  Bold
                </label>
              </Keyed>
              <Keyed enabled={keyed} active={set("italic")} label={FIELD_LABELS.italic} onClear={() => clear("italic")}>
                <label className="checks">
                  <input type="checkbox" checked={layer.italic} onChange={(event) => onChange({ italic: event.target.checked })} />
                  Italic
                </label>
              </Keyed>
            </div>
          </>
        )}
        <div className="layer-grid">
          <FractionField label="X" keyed={keyed} active={set("x")} onClear={() => clear("x")} value={layer.x} min={0} max={1} onCommit={(x) => onChange({ x })} />
          <FractionField label="Y" keyed={keyed} active={set("y")} onClear={() => clear("y")} value={layer.y} min={0} max={1} onCommit={(y) => onChange({ y })} />
          <FractionField label="Width" keyed={keyed} active={set("w")} onClear={() => clear("w")} value={layer.w} min={0.05} max={1} onCommit={(w) => onChange({ w })} />
          <FractionField label="Height" keyed={keyed} active={set("h")} onClear={() => clear("h")} value={layer.h} min={0.05} max={1} onCommit={(h) => onChange({ h })} />
        </div>
        {(layer.kind === "rect" || layer.kind === "image") && (
          <Keyed enabled={keyed} active={set("radius")} label={FIELD_LABELS.radius} onClear={() => clear("radius")}>
            <label>
              <span className="label-row"><span>Corner Radius</span><span className="muted">{Math.round(layer.radius * 200)}%</span></span>
              <input type="range" min={0} max={0.5} step={0.01} value={layer.radius} onChange={(event) => onChange({ radius: Number(event.target.value) })} />
            </label>
          </Keyed>
        )}
        <Keyed enabled={keyed} active={set("rotation")} label={FIELD_LABELS.rotation} onClear={() => clear("rotation")}>
          <label>
            <span className="label-row"><span>Rotation</span><span className="muted">{Math.round(layer.rotation || 0)}°</span></span>
            <input type="range" min={0} max={360} step={1} value={layer.rotation || 0} onChange={(event) => onChange({ rotation: Number(event.target.value) })} />
          </label>
        </Keyed>
        <Keyed enabled={keyed} active={set("opacity")} label={FIELD_LABELS.opacity} onClear={() => clear("opacity")}>
          <label>
            <span className="label-row"><span>Opacity</span><span className="muted">{layer.opacity.toFixed(2)}</span></span>
            <input type="range" min={0} max={1} step={0.01} value={layer.opacity} onChange={(event) => onChange({ opacity: Number(event.target.value) })} />
          </label>
        </Keyed>
        <Keyed enabled={keyed} active={set("depth")} label={FIELD_LABELS.depth} onClear={() => clear("depth")}>
          <label>
            <span className="label-row"><span>Depth</span><span className="muted">{layer.depth.toFixed(2)}</span></span>
            <input type="range" min={0} max={1} step={0.01} value={layer.depth} onChange={(event) => onChange({ depth: Number(event.target.value) })} />
          </label>
        </Keyed>
        {layer.kind !== "image" && (
          <Keyed enabled={keyed} active={set("thickness")} label={FIELD_LABELS.thickness} onClear={() => clear("thickness")}>
            <label>
              <span className="label-row"><span>Thickness</span><span className="muted">{(layer.thickness || 0).toFixed(2)}</span></span>
              <input type="range" min={0} max={1} step={0.01} value={layer.thickness || 0} onChange={(event) => onChange({ thickness: Number(event.target.value) })} />
            </label>
          </Keyed>
        )}
        <label className="checks">
          <input type="checkbox" checked={layer.enabled} onChange={(event) => onChange({ enabled: event.target.checked })} />
          Enabled
        </label>
        <button type="button" className="secondary" title={`Remove this ${name.toLowerCase()} layer.`} onClick={onRemove}>
          Remove {name}
        </button>
      </div>}
    </div>
  );
}

function Keyed({
  enabled,
  active,
  label,
  onClear,
  children,
}: {
  enabled: boolean;
  active: boolean;
  label: string;
  onClear: () => void;
  children: ReactNode;
}) {
  if (!enabled) return <>{children}</>;
  return (
    <div className={active ? "keyed-field on" : "keyed-field"}>
      {children}
      {active && (
        <button
          type="button"
          className="key-diamond"
          title={`Clear the ${label} value on this keyframe.`}
          aria-label={`Clear ${label} Keyframe`}
          onClick={onClear}
        >
          <span aria-hidden="true" />
        </button>
      )}
    </div>
  );
}

function FractionField({
  label,
  value,
  min,
  max,
  keyed,
  active,
  onClear,
  onCommit,
}: {
  label: string;
  value: number;
  min: number;
  max: number;
  keyed: boolean;
  active: boolean;
  onClear: () => void;
  onCommit: (value: number) => void;
}) {
  const [text, setText] = useState(() => String(round2(value)));
  const focused = useRef(false);

  useEffect(() => {
    if (!focused.current) setText(String(round2(value)));
  }, [value]);

  return (
    <Keyed enabled={keyed} active={active} label={label} onClear={onClear}>
    <label>
      <span className="label-row"><span>{label}</span></span>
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
    </Keyed>
  );
}

function round2(value: number): number {
  return Math.round(value * 100) / 100;
}
