import React, { useEffect, useImperativeHandle, useRef } from 'react';
import { StyleSheet, View } from 'react-native';
import maplibregl from 'maplibre-gl';
import 'maplibre-gl/dist/maplibre-gl.css';
import {
  CARD_ROOM, DOT_ZOOM, DOTS, type ExploreMapProps, exploreStyle, hiddenBy, IMPORTS, IMPORTS_FILL, isMarked, LINES, LINES_FROM, MARKED, MAX_ZOOM_TO_PLACE, NAMES, outlines, PADDING, PARKS, pinFeatures, PINS, trailColor, WATER,
} from '../lib/exploreStyle';
import { BASE_PHOTOS } from '../lib/mapChoice';
import { withoutPaint } from '../lib/photoTiles.web';
import type { Bounds } from '../lib/trailMap';
import { ZoomButtons } from './ZoomButtons';

/** Trails are thin, so a click this many pixels away still counts. */
const NEAR_PX = 6;

/** Every trail on one map, in browsers. ExploreMap.tsx is the one for phones. */
export default function ExploreMap({ ref, ...props }: ExploreMapProps) {
  const { choice, marked, imports, pins } = props;
  const container = useRef<HTMLDivElement>(null);
  const map = useRef<maplibregl.Map | null>(null);
  // The map outlives renders, so its handlers read the latest props from here
  const latest = useRef(props);
  latest.current = props;

  useEffect(() => {
    let created: maplibregl.Map;
    try {
      created = new maplibregl.Map({
        container: container.current!,
        style: exploreStyle(withoutPaint(BASE_PHOTOS.satellite)) as maplibregl.StyleSpecification,
        bounds: latest.current.bounds,
        fitBoundsOptions: { padding: PADDING, maxZoom: MAX_ZOOM_TO_PLACE },
        renderWorldCopies: false,
        // The screen shows the credit in full
        attributionControl: false,
        dragRotate: false,
        pitchWithRotate: false,
        touchPitch: false,
        locale: { 'Map.Title': 'Map of all trails. The list has the popular ones in view.' },
      });
    } catch {
      latest.current.onFail(); // No WebGL
      return;
    }
    created.touchZoomRotate.disableRotation();
    created.keyboard.disableRotation();
    const near = ({ x, y }: maplibregl.Point) =>
      created.isStyleLoaded() || created.getLayer(LINES)
        ? created.queryRenderedFeatures([[x - NEAR_PX, y - NEAR_PX], [x + NEAR_PX, y + NEAR_PX]], { layers: [PINS, LINES, DOTS] })
        : [];
    created.on('click', ({ point, lngLat }) => {
      const found = near(point);
      const pinned = found.filter((each) => each.layer.id === PINS);
      if (pinned.length) {
        latest.current.onPick(pinned.map(({ properties }) => ({ id: Number(properties.id), name: String(properties.name) })));
        return;
      }
      if (found.some((each) => each.layer.id === DOTS)) {
        created.easeTo({ center: lngLat, zoom: Math.max(LINES_FROM + 1, created.getZoom() + DOT_ZOOM) });
        return;
      }
      const byId = new Map(found.map((each) => [Number(each.id), { id: Number(each.id), name: String(each.properties.name) }]));
      latest.current.onPick([...byId.values()]);
    });
    created.on('mousemove', ({ point }) => {
      created.getCanvas().style.cursor = near(point).length ? 'pointer' : '';
    });
    const showView = () => {
      // Another tab is open, which leaves this one without a size
      if (!container.current?.clientWidth) return;
      latest.current.onMove(created.getBounds().toArray().flat() as Bounds, created.getZoom());
    };
    created.on('moveend', showView);
    showView();
    // A missing tile leaves a hole in the map, and the rest still works
    created.on('error', () => {});
    map.current = created;
    return () => {
      map.current = null;
      created.remove();
    };
  }, []);

  useImperativeHandle(ref, () => ({
    show: (bounds, underCard) => map.current?.fitBounds(bounds, { padding: { top: underCard ? CARD_ROOM : PADDING, right: PADDING, bottom: PADDING, left: PADDING }, maxZoom: MAX_ZOOM_TO_PLACE, duration: 800 }),
  }));

  useEffect(() => {
    const update = () => {
      const hidden = hiddenBy(choice);
      for (const id of [...Object.keys(BASE_PHOTOS), ...NAMES, PARKS, IMPORTS_FILL, IMPORTS]) {
        map.current?.setLayoutProperty(id, 'visibility', hidden.has(id) ? 'none' : 'visible');
      }
      // Photos would cover the parks, which are under the water on the drawn map
      map.current?.moveLayer(PARKS, choice.base === 'standard' ? WATER : IMPORTS_FILL);
      const color = trailColor(choice);
      map.current?.setPaintProperty(LINES, 'line-color', color);
      map.current?.setPaintProperty(DOTS, 'circle-color', color);
      map.current?.setFilter(MARKED, isMarked(marked) as maplibregl.FilterSpecification);
    };
    if (map.current?.getLayer(LINES)) update();
    else map.current?.once('styledata', update);
  }, [choice, marked]);

  // They are asked for once the map is there
  useEffect(() => {
    map.current?.getSource<maplibregl.GeoJSONSource>(IMPORTS)?.setData(outlines(imports));
  }, [imports]);

  useEffect(() => {
    const update = () => map.current?.getSource<maplibregl.GeoJSONSource>(PINS)?.setData(pinFeatures(pins, marked));
    if (map.current?.getSource(PINS)) update();
    else map.current?.once('styledata', update);
  }, [pins, marked]);

  return (
    <View style={styles.fill}>
      <div ref={container} style={{ position: 'absolute', inset: 0 }} />
      <ZoomButtons onZoom={(levels) => map.current?.zoomTo(map.current.getZoom() + levels, { duration: 200 })} />
    </View>
  );
}

const styles = StyleSheet.create({
  fill: { flex: 1 },
});
