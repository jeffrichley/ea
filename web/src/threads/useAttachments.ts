import { useState } from "react";
import type { AttachmentOut } from "../api/client";
import type { PendingAttachment } from "../components/Composer/Composer";

type Attached = PendingAttachment & { id?: string };

let nextKey = 0;

export interface Attachments {
  /** The files picked so far, as far along as each upload is. */
  attached: readonly PendingAttachment[];
  /** The ids of the files that finished uploading, for the message that sends them. */
  ids: () => string[];
  attach: (files: File[]) => void;
  detach: (key: string) => void;
  clear: () => void;
}

/** Files picked for the message being written, each uploaded by `upload` at once. */
export function useAttachments(
  upload: (file: File) => Promise<AttachmentOut>,
): Attachments {
  const [attached, setAttached] = useState<Attached[]>([]);

  const attach = (files: File[]) => {
    for (const file of files) {
      const key = `${String(Date.now())}-${String(nextKey++)}`;
      const change = (patch: Partial<Attached>) => {
        setAttached((all) =>
          all.map((a) => (a.key === key ? { ...a, ...patch } : a)),
        );
      };
      setAttached((all) => [
        ...all,
        { key, name: file.name, state: "uploading" },
      ]);
      upload(file).then(
        (saved) => {
          change({ state: "ready", id: saved.id });
        },
        () => {
          change({ state: "failed" });
        },
      );
    }
  };

  return {
    attached,
    ids: () => attached.flatMap((a) => (a.id === undefined ? [] : [a.id])),
    attach,
    detach: (key) => {
      setAttached((all) => all.filter((a) => a.key !== key));
    },
    clear: () => {
      setAttached([]);
    },
  };
}
