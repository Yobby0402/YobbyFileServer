export type PendingRecording = {
  id: string; noteId: string; mime: string; count: number; pendingMs: number
  stopped: boolean; createdAt: string
}
export type PendingChunk = { recording: string; sequence: number; durationMs: number; data: Blob }

let database: Promise<IDBDatabase> | undefined
function db() {
  database ??= new Promise<IDBDatabase>((resolve, reject) => {
    const open = indexedDB.open('yfs-voice-notes', 1)
    open.onupgradeneeded = () => {
      open.result.createObjectStore('recordings', { keyPath: 'id' })
      open.result.createObjectStore('chunks', { keyPath: ['recording', 'sequence'] })
    }
    open.onsuccess = () => resolve(open.result)
    open.onerror = () => reject(new Error('无法打开本机录音存储，请检查浏览器存储权限'))
  })
  return database
}
async function transaction<T>(names: string[], action: (tx: IDBTransaction, done: (result: T) => void) => void): Promise<T> {
  const connection = await db()
  return new Promise<T>((resolve, reject) => {
    const tx = connection.transaction(names, 'readwrite')
    let result: T
    tx.oncomplete = () => resolve(result)
    tx.onerror = () => reject(tx.error || new Error('本机录音保存失败'))
    tx.onabort = () => reject(tx.error || new Error('本机录音存储已中断'))
    action(tx, value => { result = value })
  })
}
export const pending = {
  list: () => transaction<PendingRecording[]>(['recordings'], (tx, done) => {
    tx.objectStore('recordings').getAll().onsuccess = event => done((event.target as IDBRequest).result)
  }),
  save: (item: PendingRecording) => transaction<void>(['recordings'], tx => { tx.objectStore('recordings').put(item) }),
  add: (item: PendingRecording, chunk: PendingChunk) => transaction<void>(['recordings', 'chunks'], tx => {
    tx.objectStore('recordings').put(item)
    tx.objectStore('chunks').put(chunk)
  }),
  first: (id: string) => transaction<PendingChunk | undefined>(['chunks'], (tx, done) => {
    tx.objectStore('chunks').openCursor(IDBKeyRange.bound([id, 0], [id, Number.MAX_SAFE_INTEGER])).onsuccess =
      event => done((event.target as IDBRequest<IDBCursorWithValue | null>).result?.value)
  }),
  ack: (item: PendingRecording, sequence: number) => transaction<void>(['recordings', 'chunks'], tx => {
    tx.objectStore('recordings').put(item)
    tx.objectStore('chunks').delete([item.id, sequence])
  }),
  remove: (id: string) => transaction<void>(['recordings'], tx => { tx.objectStore('recordings').delete(id) }),
}
