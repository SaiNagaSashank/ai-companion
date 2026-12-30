export type FolderHandle = FileSystemDirectoryHandle & {
  values(): AsyncIterable<FileSystemFileHandle | FolderHandle>;
  queryPermission(options: { mode: "read" }): Promise<PermissionState>;
  requestPermission(options: { mode: "read" }): Promise<PermissionState>;
};

export type FolderConnection = {
  id: string;
  handle: FolderHandle;
  autoSync: boolean;
  seenPaths: string[];
};

export type FolderFile = { path: string; file: File | FileSystemFileHandle };

export const directoryPicker = (window as Window & {
  showDirectoryPicker?: (options: { mode: "read" }) => Promise<FolderHandle>;
}).showDirectoryPicker?.bind(window);

export const fileTypes = ".md,.pdf,.csv,.docx,.xlsx,.xls,.xlsm,.txt";
const supportedExtensions = fileTypes.split(",");

export function isSupported(filename: string) {
  return supportedExtensions.some((extension) => filename.toLowerCase().endsWith(extension));
}

export async function scanFolder(handle: FolderHandle): Promise<FolderFile[]> {
  const files: FolderFile[] = [];
  const directories = [{ handle, prefix: "" }];
  for (const directory of directories) {
    for await (const entry of directory.handle.values()) {
      const path = directory.prefix + entry.name;
      if (entry.kind === "directory") directories.push({ handle: entry as FolderHandle, prefix: path + "/" });
      else if (isSupported(entry.name)) files.push({ path, file: entry as FileSystemFileHandle });
    }
  }
  return files.sort((a, b) => a.path.localeCompare(b.path));
}

async function folderStore<T>(
  mode: IDBTransactionMode,
  operation: (store: IDBObjectStore) => IDBRequest<T>,
): Promise<T> {
  const db = await new Promise<IDBDatabase>((resolve, reject) => {
    const request = indexedDB.open("companion-folder-connections", 1);
    request.onupgradeneeded = () => request.result.createObjectStore("folders");
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error);
  });
  try {
    return await new Promise<T>((resolve, reject) => {
      const transaction = db.transaction("folders", mode);
      const request = operation(transaction.objectStore("folders"));
      transaction.oncomplete = () => resolve(request.result);
      transaction.onabort = () => reject(transaction.error);
    });
  } finally {
    db.close();
  }
}

export function loadFolder(accountId: string) {
  return folderStore<FolderConnection | undefined>("readonly", (store) => store.get(accountId));
}

export async function saveFolder(accountId: string, connection: FolderConnection | undefined) {
  if (connection) await folderStore("readwrite", (store) => store.put(connection, accountId));
  else await folderStore("readwrite", (store) => store.delete(accountId));
}
