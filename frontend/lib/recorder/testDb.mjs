import { DatabaseSync } from 'node:sqlite';
import { pathToFileURL } from 'node:url';
import { Store } from './store.ts';

/** node:sqlite behind the same interface as expo-sqlite, for tests. */
export function openNodeDb(path) {
  const db = new DatabaseSync(path);
  return {
    execSync: (sql) => db.exec(sql),
    runSync: (sql, params) => ({ lastInsertRowId: Number(db.prepare(sql).run(...params).lastInsertRowid) }),
    getAllSync: (sql, params) => db.prepare(sql).all(...params),
    withTransactionSync(fn) {
      db.exec('BEGIN');
      try {
        fn();
        db.exec('COMMIT');
      } catch (e) {
        db.exec('ROLLBACK');
        throw e;
      }
    },
  };
}

// Run directly by the crash test: record without end until killed.
if (process.argv[2] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  const store = new Store(openNodeDb(process.argv[2]));
  const id = store.start('balanced', {}, null, 0);
  for (let batch = 0; ; batch++) {
    const points = Array.from({ length: 20 }, (_, i) => ({ t: batch * 20 + i + 1, lat: 37, lon: -119, ele: null, acc: null }));
    store.append(id, points, 1);
    process.stdout.write(`${(batch + 1) * 20}\n`);
  }
}
