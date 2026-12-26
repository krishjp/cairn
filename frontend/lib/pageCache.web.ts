/** A browser may be shared, so it keeps no pages. */
export const readCached = <T>(_page: string, _userId?: string): T | null => null;
export const writeCached = (_page: string, _userId: string | undefined, _data: unknown) => {};
export const clearCached = () => {};
