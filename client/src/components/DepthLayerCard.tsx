import { ArrowDown, ArrowUp, ChevronsDown, ChevronsUp, Move, Trash2 } from "lucide-react";
import { useId, useRef, useState, type ReactNode } from "react";
import type { DepthRegion } from "../api";
import { depthLayerTitle } from "../keyframes";

type Props = {
  region: DepthRegion;
  index: number;
  count: number;
  active: boolean;
  depthMax: number;
  onChange: (patch: Partial<DepthRegion>) => void;
  onActive: () => void;
  onRemove: () => void;
  onMove: (direction: -1 | 1) => void;
  fieldSet?: (name: string) => boolean;
  onClearField?: (name: string) => void;
  generating?: boolean;
  startsOpen?: boolean;
};

export function DepthLayerCard({ region, index, count, active, depthMax, onChange, onActive, onRemove, onMove, fieldSet, onClearField, generating, startsOpen = false }: Props) {
  const title = depthLayerTitle(index);
  const keyed = Boolean(onClearField);
  const set = (field: string) => Boolean(keyed && fieldSet?.(field));
  const clear = (field: string) => onClearField?.(field);
  const removeDialog = useRef<HTMLDialogElement>(null);
  const removeTitleId = `remove-${title.replace(/\s+/g, "-").toLowerCase()}`;
  const [open, setOpen] = useState(startsOpen);
  const fieldsId = useId();
  return (
    <div className={`${active ? "card layer-card active" : "card layer-card"}${open ? "" : " depth-collapsed"}`}>
      <div className="layer-title">
        <h3>{title}</h3>
        <div className="layer-title-actions depth-actions">
          <button type="button" className="secondary" title="Move this layer earlier, so the one after it wins overlaps." aria-label={`Up ${title}`} disabled={index === 0} onClick={() => onMove(-1)}>
            <ArrowUp size={18} strokeWidth={1.75} aria-hidden="true" />
            Up
          </button>
          <button type="button" className="secondary" title="Move this layer later, so it wins overlaps." aria-label={`Down ${title}`} disabled={index === count - 1} onClick={() => onMove(1)}>
            <ArrowDown size={18} strokeWidth={1.75} aria-hidden="true" />
            Down
          </button>
          <button type="button" className="secondary" title={`Ask before removing ${title}.`} aria-label={`Remove ${title}`} onClick={() => removeDialog.current?.showModal()}>
            <Trash2 size={18} strokeWidth={1.75} aria-hidden="true" />
            Remove
          </button>
          <button type="button" className="secondary" title="Select this box so it can be dragged on the preview." aria-pressed={active} aria-label={`Move ${title}`} onClick={onActive}>
            <Move size={18} strokeWidth={1.75} aria-hidden="true" />
            Move
          </button>
          <button
            type="button"
            className="secondary"
            title={open ? `Hide the ${title} controls except Focus.` : `Show the ${title} controls.`}
            aria-expanded={open}
            aria-controls={fieldsId}
            aria-label={open ? `Collapse ${title}` : `Expand ${title}`}
            onClick={() => setOpen((value) => !value)}
          >
            {open ? <ChevronsDown size={18} strokeWidth={1.75} aria-hidden="true" /> : <ChevronsUp size={18} strokeWidth={1.75} aria-hidden="true" />}
            {open ? "Collapse" : "Expand"}
          </button>
        </div>
      </div>
      <div className="fields" id={fieldsId}>
        <Fraction label="X" value={region.x} min={0} keyed={keyed} active={set("x")} onClear={() => clear("x")} onChange={(x) => onChange({ x: Math.min(x, 1 - region.w) })} />
        <Fraction label="Y" value={region.y} min={0} keyed={keyed} active={set("y")} onClear={() => clear("y")} onChange={(y) => onChange({ y: Math.min(y, 1 - region.h) })} />
        <Fraction label="Width" value={region.w} min={0.05} keyed={keyed} active={set("w")} onClear={() => clear("w")} onChange={(w) => onChange({ w: Math.min(Math.max(w, 0.05), 1 - region.x) })} />
        <Fraction label="Height" value={region.h} min={0.05} keyed={keyed} active={set("h")} onClear={() => clear("h")} onChange={(h) => onChange({ h: Math.min(Math.max(h, 0.05), 1 - region.y) })} />
        <Slider
          className="pin-focus"
          label="Focus"
          readout={region.focus.toFixed(2)}
          min={0}
          max={1}
          step={0.01}
          value={region.focus}
          keyed={keyed}
          active={set("focus")}
          onClear={() => clear("focus")}
          onChange={(focus) => onChange({ focus })}
        />
        <Slider
          label="Depth"
          readout={Math.min(region.depth_scale, depthMax).toFixed(1)}
          min={0}
          max={depthMax}
          step={0.1}
          value={Math.min(region.depth_scale, depthMax)}
          keyed={keyed}
          active={set("depth_scale")}
          onClear={() => clear("depth_scale")}
          onChange={(depth_scale) => onChange({ depth_scale })}
        />
        <Slider
          label="Depth Ease"
          readout={region.depth_ease <= 0 ? "Off" : `${Math.round(region.depth_ease * 100)}%`}
          min={0}
          max={1}
          step={0.01}
          value={Math.min(1, Math.max(0, region.depth_ease || 0))}
          keyed={keyed}
          active={set("depth_ease")}
          onClear={() => clear("depth_ease")}
          onChange={(depth_ease) => onChange({ depth_ease })}
        />
        <label className="checks" title="Estimate depth from only this box, so the rest of the frame does not set near and far.">
          <input
            type="checkbox"
            checked={Boolean(region.own_depth)}
            aria-label={`Own Depth ${title}`}
            onChange={(event) => onChange({ own_depth: event.target.checked })}
          />
          Own Depth
        </label>
        {generating && region.own_depth ? <p>Generating Depth</p> : null}
        <label className="checks" title="Stretch the height already measured in this box to its own near and far, so another part of the frame does not squeeze it or move it between frames.">
          <input
            type="checkbox"
            checked={Boolean(region.local_depth)}
            aria-label={`Local Depth ${title}`}
            onChange={(event) => onChange({ local_depth: event.target.checked })}
          />
          Local Depth
        </label>
      </div>
      <dialog className="dialog" ref={removeDialog} aria-labelledby={removeTitleId}>
        <h2 id={removeTitleId}>Remove {title}</h2>
        <p>Are you sure? This removes {title}.</p>
        <div className="row">
          <button
            type="button"
            className="danger"
            title={`Remove ${title}.`}
            onClick={() => {
              removeDialog.current?.close();
              onRemove();
            }}
          >
            Remove
          </button>
          <button type="button" className="secondary" title={`Keep ${title}.`} onClick={() => removeDialog.current?.close()}>
            Cancel
          </button>
        </div>
      </dialog>
    </div>
  );
}

function Fraction({
  label,
  value,
  min,
  keyed,
  active,
  onClear,
  onChange,
}: {
  label: string;
  value: number;
  min: number;
  keyed: boolean;
  active: boolean;
  onClear: () => void;
  onChange: (value: number) => void;
}) {
  return (
    <Keyed label={label} readout={value.toFixed(2)} keyed={keyed} active={active} onClear={onClear}>
      <input type="range" min={min} max={1} step={0.01} value={Math.min(1, Math.max(min, value))} onChange={(event) => onChange(Number(event.target.value))} aria-label={label} />
    </Keyed>
  );
}

function Slider({
  className,
  label,
  readout,
  min,
  max,
  step,
  value,
  keyed,
  active,
  onClear,
  onChange,
}: {
  className?: string;
  label: string;
  readout: string;
  min: number;
  max: number;
  step: number;
  value: number;
  keyed: boolean;
  active: boolean;
  onClear: () => void;
  onChange: (value: number) => void;
}) {
  return (
    <Keyed className={className} label={label} readout={readout} keyed={keyed} active={active} onClear={onClear}>
      <input type="range" min={min} max={max} step={step} value={value} onChange={(event) => onChange(Number(event.target.value))} />
    </Keyed>
  );
}

function Keyed({
  className,
  label,
  readout,
  keyed,
  active,
  onClear,
  children,
}: {
  className?: string;
  label: string;
  readout: string;
  keyed: boolean;
  active: boolean;
  onClear: () => void;
  children: ReactNode;
}) {
  const classes = [keyed && active ? "keyed-field on" : "keyed-field", className].filter(Boolean).join(" ");
  return (
    <div className={classes}>
      <label>
        <span className="label-row">
          <span>{label}</span>
          <span className="muted">{readout}</span>
        </span>
        {children}
      </label>
      {keyed && active && (
        <button type="button" className="key-diamond" title={`Clear the ${label} value on this keyframe.`} aria-label={`Clear ${label} Keyframe`} onClick={onClear}>
          <span aria-hidden="true" />
        </button>
      )}
    </div>
  );
}
