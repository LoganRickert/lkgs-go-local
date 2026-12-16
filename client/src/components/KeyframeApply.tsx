import { useEffect, useRef, useState } from "react";
import type { Layer, Photo } from "../api";
import { FIELD_LABELS, fieldsFor, formatField, FRAMING_FIELDS, depthLayerTitle, layerHeading, layerKey, REGION_FIELDS, regionKey } from "../keyframes";

function SectionToggle({
  label,
  ids,
  checked,
  onToggle,
}: {
  label: string;
  ids: string[];
  checked: Set<string>;
  onToggle: (ids: string[]) => void;
}) {
  const full = ids.length > 0 && ids.every((id) => checked.has(id));
  return (
    <button
      type="button"
      className="secondary"
      title={full ? `Clear every value in ${label}.` : `Check every value in ${label}.`}
      aria-label={full ? `Clear All ${label}` : `Select All ${label}`}
      aria-pressed={full}
      onClick={() => onToggle(ids)}
    >
      {full ? "Clear All" : "Select All"}
    </button>
  );
}

const PICTURE_FIELDS = FRAMING_FIELDS.filter((field) => field.name === "zoom" || field.name === "pan_x" || field.name === "pan_y" || field.name === "view_roll");
const FULL_FRAME_FIELDS = FRAMING_FIELDS.filter((field) => field.name === "auto_focus" || field.name === "focus" || field.name === "depth_scale" || field.name === "depth_ease");

function fieldIds(photo: Photo, frame: Photo): string[] {
  const ids = FRAMING_FIELDS.map((field) => `framing:${field.name}`);
  frame.layers.forEach((layer, index) => {
    const key = layerKey(photo.layers[index] ?? layer, index);
    for (const field of fieldsFor(layer.kind)) ids.push(`layer:${key}:${field.name}`);
  });
  (frame.depth_regions ?? []).forEach((region, index) => {
    const key = regionKey(photo.depth_regions?.[index] ?? region, index);
    for (const field of REGION_FIELDS) ids.push(`region:${key}:${field.name}`);
  });
  return ids;
}

type Props = {
  open: boolean;
  photo: Photo;
  frame: Photo;
  onApply: (direction: "left" | "right" | "all", checked: Set<string>) => void;
  onClose: () => void;
};

export function KeyframeApply({ open, photo, frame, onApply, onClose }: Props) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [checked, setChecked] = useState<Set<string>>(new Set());
  useEffect(() => {
    const node = dialog.current;
    if (!node) return;
    if (open && !node.open) {
      setChecked(new Set());
      node.showModal();
    }
    if (!open && node.open) node.close();
  }, [open]);

  function toggle(id: string) {
    setChecked((current) => {
      const next = new Set(current);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }

  const ids = fieldIds(photo, frame);
  const allChecked = ids.length > 0 && ids.every((id) => checked.has(id));

  function toggleAll() {
    setChecked(allChecked ? new Set() : new Set(ids));
  }

  function toggleGroup(group: string[]) {
    setChecked((current) => {
      const next = new Set(current);
      const full = group.length > 0 && group.every((id) => next.has(id));
      for (const id of group) {
        if (full) next.delete(id);
        else next.add(id);
      }
      return next;
    });
  }

  return (
    <dialog className="dialog keyframe" ref={dialog} aria-labelledby="keyframe-apply-title" onClose={onClose}>
      <div className="keyframe-head">
        <h2 id="keyframe-apply-title">Apply a Current Setting to All Keyframes</h2>
        <button
          type="button"
          className="secondary"
          title={allChecked ? "Clear every value." : "Check every value."}
          aria-pressed={allChecked}
          onClick={toggleAll}
        >
          {allChecked ? "Clear All" : "Select All"}
        </button>
      </div>
      <p>Check the values to copy. A saved keyframe is updated only when it already has that value. This does not create a keyframe.</p>
      <fieldset aria-labelledby="keyframe-section-picture">
        <div className="keyframe-section">
          <span id="keyframe-section-picture">Picture</span>
          <SectionToggle label="Picture" ids={PICTURE_FIELDS.map((field) => `framing:${field.name}`)} checked={checked} onToggle={toggleGroup} />
        </div>
        {PICTURE_FIELDS.map((field) => {
          const id = `framing:${field.name}`;
          const value = frame[field.name as keyof Photo];
          return (
            <label className="checks" key={id}>
              <input type="checkbox" checked={checked.has(id)} onChange={() => toggle(id)} />
              <span>{FIELD_LABELS[field.name]}</span>
              <span className="muted">{formatField(field.name, value)}</span>
            </label>
          );
        })}
      </fieldset>
      <fieldset aria-labelledby="keyframe-section-full-frame">
        <div className="keyframe-section">
          <span id="keyframe-section-full-frame">Full Frame</span>
          <SectionToggle label="Full Frame" ids={FULL_FRAME_FIELDS.map((field) => `framing:${field.name}`)} checked={checked} onToggle={toggleGroup} />
        </div>
        {FULL_FRAME_FIELDS.map((field) => {
          const id = `framing:${field.name}`;
          const value = frame[field.name as keyof Photo];
          return (
            <label className="checks" key={id}>
              <input type="checkbox" checked={checked.has(id)} onChange={() => toggle(id)} />
              <span>{FIELD_LABELS[field.name]}</span>
              <span className="muted">{formatField(field.name, value)}</span>
            </label>
          );
        })}
      </fieldset>
      {frame.layers.map((layer, index) => {
        const key = layerKey(photo.layers[index] ?? layer, index);
        return (
          <fieldset key={key} aria-labelledby={`keyframe-section-${key}`}>
            <div className="keyframe-section">
              <span id={`keyframe-section-${key}`}>{layerHeading(layer, index, frame.layers)}</span>
              <SectionToggle
                label={layerHeading(layer, index, frame.layers)}
                ids={fieldsFor(layer.kind).map((field) => `layer:${key}:${field.name}`)}
                checked={checked}
                onToggle={toggleGroup}
              />
            </div>
            {fieldsFor(layer.kind).map((field) => {
              const id = `layer:${key}:${field.name}`;
              const value = layer[field.name as keyof Layer];
              return (
                <label className="checks" key={id}>
                  <input type="checkbox" checked={checked.has(id)} onChange={() => toggle(id)} />
                  <span>{FIELD_LABELS[field.name] ?? field.name}</span>
                  <span className="muted">{formatField(field.name, value)}</span>
                </label>
              );
            })}
          </fieldset>
        );
      })}
      {(frame.depth_regions ?? []).map((region, index) => {
        const key = regionKey(photo.depth_regions?.[index] ?? region, index);
        const title = depthLayerTitle(index);
        return (
          <fieldset key={key} aria-labelledby={`keyframe-section-region-${key}`}>
            <div className="keyframe-section">
              <span id={`keyframe-section-region-${key}`}>{title}</span>
              <SectionToggle
                label={title}
                ids={REGION_FIELDS.map((field) => `region:${key}:${field.name}`)}
                checked={checked}
                onToggle={toggleGroup}
              />
            </div>
            {REGION_FIELDS.map((field) => {
              const id = `region:${key}:${field.name}`;
              const value = region[field.name as keyof typeof region];
              return (
                <label className="checks" key={id}>
                  <input type="checkbox" checked={checked.has(id)} onChange={() => toggle(id)} />
                  <span>{FIELD_LABELS[field.name] ?? field.name}</span>
                  <span className="muted">{formatField(field.name, value)}</span>
                </label>
              );
            })}
          </fieldset>
        );
      })}
      <div className="keyframe-foot">
        <p className="muted keyframe-note">Left updates saved keyframes before this one. Right updates saved keyframes after this one. All updates every saved keyframe. Nothing new is created.</p>
        <div className="keyframe-actions">
          <button type="button" className="secondary" title="Close without copying values." onClick={() => dialog.current?.close()}>
            Cancel
          </button>
          <div className="keyframe-apply">
            <button type="button" title="Update checked values on saved keyframes before this one. Does not create a keyframe." onClick={() => onApply("left", checked)}>
              Apply Left
            </button>
            <button type="button" title="Update checked values on saved keyframes after this one. Does not create a keyframe." onClick={() => onApply("right", checked)}>
              Apply Right
            </button>
            <button type="button" title="Update checked values on every saved keyframe. Does not create a keyframe." onClick={() => onApply("all", checked)}>
              Apply All
            </button>
          </div>
        </div>
      </div>
    </dialog>
  );
}
