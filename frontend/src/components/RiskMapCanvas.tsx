'use client';
import React, { useEffect, useRef, useState } from 'react';
import { ChevronDown, ChevronUp, Layers, LocateFixed } from 'lucide-react';
import maplibregl, { type GeoJSONSource, type StyleSpecification } from 'maplibre-gl';
import type { PropertyAssessment } from '@/types/propshield';
import { useLang } from '@/lib/i18n';
import { TIER_HEX, TIER_ORDER, tierOf } from '@/lib/tier';

export interface MapLayers {
  flood: boolean;
  fire: boolean;
  buffer: boolean;
}

interface Props {
  properties: PropertyAssessment[];
  selectedId: string;
  onSelect: (id: string) => void;
  layers: MapLayers;
  onChangeLayers: (l: MapLayers) => void;
}

// Free, token-less tiles: Esri World Light Gray Canvas basemap + labels, FEMA's
// public NFHL WMS (layer 28 = flood hazard zones) and LA County's CAL FIRE FHSZ.
// (CARTO tiles answer "API key required" to browser requests, so not used.)
const ESRI = 'https://server.arcgisonline.com/ArcGIS/rest/services/Canvas';
const BASEMAP = [`${ESRI}/World_Light_Gray_Base/MapServer/tile/{z}/{y}/{x}`];
const LABELS = [`${ESRI}/World_Light_Gray_Reference/MapServer/tile/{z}/{y}/{x}`];
const FEMA_WMS =
  'https://hazards.fema.gov/arcgis/services/public/NFHLWMS/MapServer/WMSServer?service=WMS&request=GetMap' +
  '&layers=28&styles=&format=image/png&transparent=true&version=1.1.1&srs=EPSG:3857&width=256&height=256' +
  '&bbox={bbox-epsg-3857}';
const LA_FHSZ =
  'https://arcgis.gis.lacounty.gov/arcgis/rest/services/LACounty_Dynamic/Hazards/MapServer/export' +
  '?bbox={bbox-epsg-3857}&bboxSR=3857&imageSR=3857&size=256,256&format=png32&transparent=true' +
  '&layers=show:18,19&f=image';

const BUFFER_M = 30.48; // 100 ft
const PROPERTY_ZOOM = 17; // building scale: the 100 ft buffer is ~100 px across
const BUFFER_VISIBLE_ZOOM = 14; // below this the buffer is smaller than the selection ring
const NARROW_MAP_PX = 560; // layer panel starts collapsed on narrower maps

const STYLE: StyleSpecification = {
  version: 8,
  sources: {
    basemap: {
      type: 'raster',
      tiles: BASEMAP,
      tileSize: 256,
      attribution: 'Esri, HERE, Garmin, © OpenStreetMap contributors',
      maxzoom: 16,
    },
    labels: { type: 'raster', tiles: LABELS, tileSize: 256, maxzoom: 16 },
    fhsz: { type: 'raster', tiles: [LA_FHSZ], tileSize: 256, attribution: 'CAL FIRE FHSZ via LA County GIS' },
    fema: { type: 'raster', tiles: [FEMA_WMS], tileSize: 256, attribution: 'FEMA NFHL' },
    buffer: { type: 'geojson', data: { type: 'FeatureCollection', features: [] } },
    props: { type: 'geojson', data: { type: 'FeatureCollection', features: [] } },
  },
  layers: [
    { id: 'basemap', type: 'raster', source: 'basemap' },
    { id: 'fhsz', type: 'raster', source: 'fhsz', paint: { 'raster-opacity': 0.45 } },
    { id: 'fema', type: 'raster', source: 'fema', paint: { 'raster-opacity': 0.6 } },
    { id: 'labels', type: 'raster', source: 'labels' },
    { id: 'buffer-fill', type: 'fill', source: 'buffer', paint: { 'fill-color': '#B97A0E', 'fill-opacity': 0.12 } },
    {
      id: 'buffer-line',
      type: 'line',
      source: 'buffer',
      paint: { 'line-color': '#B97A0E', 'line-width': 1.5, 'line-dasharray': [2, 2] },
    },
    {
      id: 'props-selected',
      type: 'circle',
      source: 'props',
      filter: ['==', ['get', 'id'], ''],
      paint: { 'circle-radius': 13, 'circle-color': 'rgba(0,0,0,0)', 'circle-stroke-color': '#1B2A35', 'circle-stroke-width': 2 },
    },
    {
      id: 'props',
      type: 'circle',
      source: 'props',
      paint: {
        'circle-radius': 7,
        'circle-color': ['get', 'color'],
        'circle-stroke-color': '#FFFFFF',
        'circle-stroke-width': 2,
      },
    },
  ],
};

function circlePolygon(lng: number, lat: number, r: number) {
  const dLat = r / 111_320;
  const dLng = r / (111_320 * Math.cos((lat * Math.PI) / 180));
  const ring = Array.from({ length: 65 }, (_, i) => {
    const a = (i / 64) * 2 * Math.PI;
    return [lng + dLng * Math.cos(a), lat + dLat * Math.sin(a)];
  });
  return { type: 'Feature' as const, properties: {}, geometry: { type: 'Polygon' as const, coordinates: [ring] } };
}

export function RiskMapCanvas({ properties, selectedId, onSelect, layers, onChangeLayers }: Props) {
  const { t } = useLang();
  const containerRef = useRef<HTMLDivElement | null>(null);
  const mapRef = useRef<maplibregl.Map | null>(null);
  const onSelectRef = useRef(onSelect);
  const fittedKey = useRef('');
  const zoomBtnRef = useRef<HTMLButtonElement | null>(null);
  const [ready, setReady] = useState(false);
  const [zoom, setZoom] = useState(11);
  const [narrow, setNarrow] = useState(false);
  const [panelChoice, setPanelChoice] = useState<boolean | null>(null); // user's choice wins over the width default
  const panelOpen = panelChoice ?? !narrow;
  onSelectRef.current = onSelect;

  // Collapse the layer panel by default on narrow maps (e.g. a 1024 px window).
  useEffect(() => {
    const el = containerRef.current?.parentElement;
    if (!el || typeof ResizeObserver === 'undefined') return;
    const ro = new ResizeObserver(([entry]) => setNarrow(entry.contentRect.width < NARROW_MAP_PX));
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  useEffect(() => {
    if (!containerRef.current) return;
    const map = new maplibregl.Map({
      container: containerRef.current,
      style: STYLE,
      center: [-118.15, 34.16],
      zoom: 11,
      attributionControl: { compact: true },
      preserveDrawingBuffer: true, // lets screenshots / report snapshots read the canvas
    });
    map.addControl(new maplibregl.NavigationControl({ showCompass: false }), 'top-right');
    map.addControl(new maplibregl.ScaleControl({ unit: 'imperial' }), 'bottom-left');
    // 'load' waits for every first-view tile (slow FEMA WMS); markers only need the style.
    map.once('style.load', () => setReady(true));
    map.once('load', () => setReady(true));
    // MapLibre opens the compact attribution the first time a source adds text to it. Close it that
    // once, so it starts as its (i) button and never covers the scale bar or the buffer hint; (i) still opens it.
    const attrib = containerRef.current.querySelector('.maplibregl-ctrl-attrib');
    const attribObserver = new MutationObserver(() => {
      if (attrib?.classList.contains('maplibregl-compact-show')) {
        attrib.classList.remove('maplibregl-compact-show');
        attribObserver.disconnect();
      }
    });
    if (attrib) attribObserver.observe(attrib, { attributes: true, attributeFilter: ['class'] });
    map.on('zoomend', () => setZoom(map.getZoom()));
    map.on('click', 'props', (e) => {
      const id = e.features?.[0]?.properties?.id;
      if (typeof id === 'string') onSelectRef.current(id);
    });
    map.on('mouseenter', 'props', () => (map.getCanvas().style.cursor = 'pointer'));
    map.on('mouseleave', 'props', () => (map.getCanvas().style.cursor = ''));
    mapRef.current = map;
    return () => {
      attribObserver.disconnect();
      map.remove();
      mapRef.current = null;
      setReady(false);
    };
  }, []);

  // Property markers; fit the view whenever the set of properties changes.
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !ready) return;
    const located = properties.filter((p) => p.coordinates);
    (map.getSource('props') as GeoJSONSource).setData({
      type: 'FeatureCollection',
      features: located.map((p) => ({
        type: 'Feature',
        properties: { id: p.property_id, color: TIER_HEX[tierOf(p)] },
        geometry: { type: 'Point', coordinates: [p.coordinates!.lng, p.coordinates!.lat] },
      })),
    });
    const key = located.map((p) => p.property_id).join('|');
    if (key && key !== fittedKey.current) {
      fittedKey.current = key;
      const b = new maplibregl.LngLatBounds();
      located.forEach((p) => b.extend([p.coordinates!.lng, p.coordinates!.lat]));
      map.fitBounds(b, { padding: 60, maxZoom: 15, duration: 0 });
    }
  }, [properties, ready]);

  // Selection ring, 100 ft buffer, and pan to the selected property.
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !ready) return;
    const sel = properties.find((p) => p.property_id === selectedId);
    map.setFilter('props-selected', ['==', ['get', 'id'], selectedId]);
    (map.getSource('buffer') as GeoJSONSource).setData({
      type: 'FeatureCollection',
      features: sel?.coordinates ? [circlePolygon(sel.coordinates.lng, sel.coordinates.lat, BUFFER_M)] : [],
    });
    if (sel?.coordinates) map.easeTo({ center: [sel.coordinates.lng, sel.coordinates.lat], duration: 600 });
  }, [selectedId, properties, ready]);

  useEffect(() => {
    const map = mapRef.current;
    if (!map || !ready) return;
    map.setLayoutProperty('fema', 'visibility', layers.flood ? 'visible' : 'none');
    map.setLayoutProperty('fhsz', 'visibility', layers.fire ? 'visible' : 'none');
    for (const id of ['buffer-fill', 'buffer-line']) map.setLayoutProperty(id, 'visibility', layers.buffer ? 'visible' : 'none');
  }, [layers, ready]);

  const selected = properties.find((p) => p.property_id === selectedId);
  const zoomToSelected = () => {
    if (selected?.coordinates)
      mapRef.current?.flyTo({ center: [selected.coordinates.lng, selected.coordinates.lat], zoom: PROPERTY_ZOOM });
  };
  const showBufferHint = ready && layers.buffer && !!selected?.coordinates && zoom < BUFFER_VISIBLE_ZOOM;

  const toggles: [keyof MapLayers, string][] = [
    ['flood', t('layer_flood')],
    ['fire', t('layer_fire')],
    ['buffer', t('layer_buffer')],
  ];

  return (
    <div className="relative min-h-0 flex-1">
      <div ref={containerRef} className="absolute inset-0" />
      {/* Kept clear of the zoom controls (right) and of the scale / attribution row (bottom). */}
      <div className="absolute left-3 top-3 z-10 flex max-h-[calc(100%-4.5rem)] max-w-[calc(100%-5.5rem)] flex-col overflow-auto rounded border border-rule bg-panel/95 text-[13px]">
        <button
          type="button"
          onClick={() => setPanelChoice(!panelOpen)}
          aria-expanded={panelOpen}
          aria-controls="map-layer-panel"
          aria-label={panelOpen ? t('layers_hide') : t('layers_show')}
          className="flex items-center gap-1.5 px-3 py-2 font-semibold text-ink hover:bg-hairline/40 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-[-2px] focus-visible:outline-flood"
        >
          <Layers className="h-4 w-4 text-muted" aria-hidden="true" />
          {t('layers_title')}
          {panelOpen ? <ChevronUp className="ml-auto h-4 w-4" aria-hidden="true" /> : <ChevronDown className="ml-auto h-4 w-4" aria-hidden="true" />}
        </button>
        {panelOpen && (
          <fieldset id="map-layer-panel" className="px-3 pb-2.5">
            <legend className="sr-only">{t('layers_title')}</legend>
            {toggles.map(([key, label]) => (
              <label key={key} className="flex cursor-pointer items-center gap-2 py-0.5 text-muted">
                <input
                  type="checkbox"
                  checked={layers[key]}
                  onChange={(e) => onChangeLayers({ ...layers, [key]: e.target.checked })}
                  className="accent-flood"
                />
                {label}
              </label>
            ))}
            <div className="mt-2 flex flex-wrap gap-x-3 gap-y-1 border-t border-hairline pt-2">
              {TIER_ORDER.map((tier) => (
                <span key={tier} className="flex items-center gap-1.5 text-[12px] text-muted">
                  <span className="h-2.5 w-2.5 rounded-full" style={{ background: TIER_HEX[tier] }} />
                  {t(`tier_${tier}`)}
                </span>
              ))}
              <span className="flex items-center gap-1.5 text-[12px] text-muted">
                <span className="h-0 w-4 border-t-2 border-dashed" style={{ borderColor: TIER_HEX.ELEVATED }} />
                {t('layer_buffer')}
              </span>
            </div>
          </fieldset>
        )}
      </div>
      {/* Sits under MapLibre's +/- group (top-right, 10 px margin, two 29 px buttons). */}
      <button
        ref={zoomBtnRef}
        type="button"
        onClick={zoomToSelected}
        disabled={!ready || !selected?.coordinates}
        title={t('zoom_to_property')}
        aria-label={t('zoom_to_property')}
        className="absolute right-[10px] top-[88px] z-10 flex h-[30px] w-[30px] items-center justify-center rounded border border-rule bg-panel text-ink hover:bg-paper focus-visible:outline focus-visible:outline-2 focus-visible:outline-flood disabled:cursor-not-allowed disabled:opacity-40"
      >
        <LocateFixed className="h-4 w-4" aria-hidden="true" />
      </button>
      {showBufferHint && (
        <button
          type="button"
          onClick={() => {
            // This chip disappears once the map passes zoom 14; keep keyboard focus on a control that stays.
            zoomBtnRef.current?.focus();
            zoomToSelected();
          }}
          className="absolute bottom-9 left-1/2 z-10 max-w-[calc(100%-1.5rem)] -translate-x-1/2 rounded border border-rule bg-panel/95 px-2.5 py-1 text-[12px] text-ink hover:bg-paper focus-visible:outline focus-visible:outline-2 focus-visible:outline-flood"
        >
          {t('buffer_hint')}
        </button>
      )}
    </div>
  );
}
