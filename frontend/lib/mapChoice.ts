/** What the Explore map can show. */
export type BaseMap = 'standard' | 'satellite' | 'topo';

export interface MapChoice {
  base: BaseMap;
  showsParks: boolean;
  /** For admins only. */
  showsImports: boolean;
}

export const FIRST_CHOICE: MapChoice = { base: 'standard', showsParks: true, showsImports: false };

/** Imported areas: warm, as everything else on the map is green. */
export const IMPORTS_COLOR = '#E0A458';

const usgs = (service: string) => `https://basemap.nationalmap.gov/arcgis/rest/services/${service}/MapServer/tile/{z}/{y}/{x}`;

/** The National Map: public domain, no key, and in detail for the US only. */
export const BASE_PHOTOS: Record<Exclude<BaseMap, 'standard'>, string> = {
  satellite: usgs('USGSImageryOnly'),
  topo: usgs('USGSTopo'),
};
export const PHOTO_MAX_ZOOM = 16;

/** One square of it, to show what it looks like: the main canyon of Zion. */
export const sampleOf = (base: keyof typeof BASE_PHOTOS) =>
  BASE_PHOTOS[base].replace('{z}', '12').replace('{y}', '1589').replace('{x}', '762');
