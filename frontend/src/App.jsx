import { useEffect, useRef, useState } from 'react';
import L from 'leaflet';

const API_BASE = import.meta.env.VITE_API_BASE || '';
const RISK_COLORS = ['#2e7d32', '#f9a825', '#ef6c00', '#c62828', '#4a0000'];
const RISK_LABELS = ['Low', 'Moderate', 'High', 'Severe', 'No Travel'];
const ROUTE_COLORS = ['#1565c0', '#6a1b9a', '#00838f'];

function fmtTime(iso) {
  return new Date(iso).toLocaleString(undefined, {
    month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit',
  });
}

function defaultDeparture() {
  const d = new Date(Date.now() + 2 * 60 * 60 * 1000);
  d.setMinutes(0, 0, 0);
  const pad = (n) => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

export default function App() {
  const [form, setForm] = useState({
    origin: 'Dallas, TX',
    destination: 'Denver, CO',
    departure_time: defaultDeparture(),
    load_weight_lb: 35000,
    sample_interval_miles: 25,
  });
  const [result, setResult] = useState(null);
  const [selected, setSelected] = useState(0);
  const [heatmap, setHeatmap] = useState(null);
  const [heatHour, setHeatHour] = useState(0);
  const [showHeat, setShowHeat] = useState(true);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');

  const mapRef = useRef(null);
  const layersRef = useRef(null);

  useEffect(() => {
    if (mapRef.current) return;
    const map = L.map('map').setView([37.5, -98.5], 5);
    L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
      attribution: '&copy; OpenStreetMap contributors',
      maxZoom: 18,
    }).addTo(map);
    layersRef.current = L.layerGroup().addTo(map);
    mapRef.current = map;
  }, []);

  useEffect(() => {
    const map = mapRef.current;
    const layers = layersRef.current;
    if (!map || !layers) return;
    layers.clearLayers();
    if (!result) return;

    const bounds = [];
    // Heat layer first (under routes): translucent circles colored by risk.
    if (showHeat && heatmap) {
      heatmap.points.forEach((p) => {
        const hour = p.hours[heatHour];
        if (!hour || hour.risk_level === 0) return;
        L.circle([p.lat, p.lon], {
          radius: 28000,
          color: RISK_COLORS[hour.risk_level],
          weight: 0,
          fillColor: RISK_COLORS[hour.risk_level],
          fillOpacity: 0.18 + hour.risk_level * 0.12,
        })
          .bindPopup(
            `<strong>${hour.risk_label}</strong> at ${fmtTime(hour.time)}<br/>` +
            `Wind ${hour.wind_mph} mph<br/>Rain ${hour.rain_in_hr} in/hr<br/>Snow ${hour.snow_in_hr} in/hr`,
          )
          .addTo(layers);
      });
    }

    result.routes.forEach((route, i) => {
      const isRecommended = route.recommended;
      const isSelected = i === selected;
      L.polyline(route.geometry, {
        color: ROUTE_COLORS[i % ROUTE_COLORS.length],
        weight: isRecommended ? 6 : 3,
        opacity: isSelected || isRecommended ? 0.95 : 0.45,
      }).addTo(layers);
      route.geometry.forEach((pt) => bounds.push(pt));

      if (isSelected) {
        route.checkpoints.forEach((cp) => {
          L.circleMarker([cp.lat, cp.lon], {
            radius: 7,
            color: '#ffffff',
            weight: 2,
            fillColor: RISK_COLORS[cp.risk_level],
            fillOpacity: 1,
          })
            .bindPopup(
              `<strong>${cp.risk_label}</strong> — mile ${cp.distance_along_miles}<br/>` +
              `ETA ${fmtTime(cp.eta)}<br/>` +
              `Wind ${cp.wind_mph} mph (gusts ${cp.gust_mph} mph)<br/>` +
              `Rain ${cp.rain_in_hr} in/hr<br/>Snow ${cp.snow_in_hr} in/hr` +
              (cp.load_adjusted ? '<br/>Risk raised by load rule' : ''),
            )
            .addTo(layers);
        });
      }
    });
    if (bounds.length) map.fitBounds(bounds, { padding: [30, 30] });
  }, [result, selected, heatmap, heatHour, showHeat]);

  async function handleSubmit(e) {
    e.preventDefault();
    setLoading(true);
    setError('');
    setHeatmap(null);
    try {
      const payload = {
        ...form,
        load_weight_lb: Number(form.load_weight_lb),
        sample_interval_miles: Number(form.sample_interval_miles),
        departure_time: new Date(form.departure_time).toISOString(),
      };
      const resp = await fetch(`${API_BASE}/api/routes/`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });
      const data = await resp.json();
      if (!resp.ok) throw new Error(data.error || `Request failed (${resp.status})`);
      setResult(data);
      setSelected(data.recommended_index ?? 0);

      // Corridor heatmap (0-48h) reuses the returned geometries.
      const heatResp = await fetch(`${API_BASE}/api/heatmap/`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          demo: Boolean(data.demo),
          load_weight_lb: payload.load_weight_lb,
          routes: data.routes.map((r) => ({ geometry: r.geometry })),
        }),
      });
      if (heatResp.ok) {
        setHeatmap(await heatResp.json());
        setHeatHour(0);
      }
    } catch (err) {
      setError(err.message);
      setResult(null);
    } finally {
      setLoading(false);
    }
  }

  const update = (field) => (e) => setForm({ ...form, [field]: e.target.value });
  const selectedRoute = result?.routes[selected];

  return (
    <div className="layout">
      <header>
        <h1>Weather-Aware Truck Routing</h1>
        <p>Compare route options by forecast weather risk at the truck&apos;s estimated arrival time at each checkpoint.</p>
      </header>

      <form className="panel form" onSubmit={handleSubmit}>
        <label>Origin
          <input value={form.origin} onChange={update('origin')} required placeholder="Dallas, TX" />
        </label>
        <label>Destination
          <input value={form.destination} onChange={update('destination')} required placeholder="Denver, CO" />
        </label>
        <label>Departure date/time
          <input type="datetime-local" value={form.departure_time} onChange={update('departure_time')} required />
        </label>
        <label>Load weight (lb)
          <input type="number" min="0" step="500" value={form.load_weight_lb} onChange={update('load_weight_lb')} required />
        </label>
        <label>Weather sample every
          <select value={form.sample_interval_miles} onChange={update('sample_interval_miles')}>
            <option value={10}>10 miles</option>
            <option value={25}>25 miles</option>
            <option value={50}>50 miles</option>
          </select>
        </label>
        <button type="submit" disabled={loading}>{loading ? 'Checking routes and weather...' : 'Find safest route'}</button>
      </form>

      {error && <div className="panel error">Error: {error}</div>}
      {result?.demo && (
        <div className="panel error" role="status">
          Demo data: a live routing/weather service was unreachable, so seeded
          synthetic routes and weather are shown. Risk and recommendation logic
          are the real production code paths.
        </div>
      )}

      {result && (
        <section className="cards">
          {result.routes.map((route, i) => (
            <article
              key={i}
              className={`panel card ${i === selected ? 'selected' : ''}`}
              onClick={() => setSelected(i)}
            >
              <h2>
                <span className="swatch" style={{ background: ROUTE_COLORS[i % ROUTE_COLORS.length] }} />
                Route {i + 1}
                {route.recommended && <span className="badge">Recommended</span>}
              </h2>
              <dl>
                <div><dt>Distance</dt><dd>{route.distance_miles} mi</dd></div>
                <div><dt>Drive time</dt><dd>{route.duration_hours} hrs</dd></div>
                <div><dt>ETA</dt><dd>{fmtTime(route.arrival_time)}</dd></div>
                <div><dt>No Travel miles</dt><dd>{route.summary.no_travel_miles}</dd></div>
                <div><dt>Severe miles</dt><dd>{route.summary.severe_miles}</dd></div>
                <div><dt>High miles</dt><dd>{route.summary.high_miles}</dd></div>
                <div><dt>Average risk</dt><dd>{route.summary.average_risk_label} ({route.summary.average_risk_score})</dd></div>
              </dl>
            </article>
          ))}
        </section>
      )}

      <section className="panel">
        <div className="map-toolbar">
          <strong>Map</strong>
          <span className="legend">
            {RISK_LABELS.map((label, i) => (
              <span key={label}><i style={{ background: RISK_COLORS[i] }} />{label}</span>
            ))}
          </span>
        </div>
        <div id="map" />
        {heatmap && (
          <div className="slider-row">
            <label>
              <input type="checkbox" checked={showHeat} onChange={(e) => setShowHeat(e.target.checked)} />
              Corridor weather heatmap
            </label>
            <input
              type="range" min="0" max="48" step="1" value={heatHour}
              onChange={(e) => setHeatHour(Number(e.target.value))}
              disabled={!showHeat}
            />
            <span>
              +{heatHour}h — {fmtTime(heatmap.points[0].hours[heatHour].time)}
            </span>
          </div>
        )}
      </section>

      {selectedRoute && (
        <section className="panel">
          <h2>Route {selected + 1} checkpoints (every {result.sample_interval_miles} miles)</h2>
          <div className="table-wrap">
            <table>
              <thead>
                <tr><th>Mile</th><th>ETA</th><th>Wind mph</th><th>Gusts mph</th><th>Rain in/hr</th><th>Snow in/hr</th><th>Risk</th></tr>
              </thead>
              <tbody>
                {selectedRoute.checkpoints.map((cp, i) => (
                  <tr key={i}>
                    <td>{cp.distance_along_miles}</td>
                    <td>{fmtTime(cp.eta)}</td>
                    <td>{cp.wind_mph}</td>
                    <td>{cp.gust_mph}</td>
                    <td>{cp.rain_in_hr}</td>
                    <td>{cp.snow_in_hr}</td>
                    <td><span className="risk" style={{ background: RISK_COLORS[cp.risk_level] }}>{cp.risk_label}</span></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}

      <footer>
        Routing: OSRM / OpenStreetMap. Geocoding: Nominatim. Weather: Open-Meteo.
        Recommendation: fewest No Travel miles, then Severe, then High, then lowest average risk, then shortest time.
      </footer>
    </div>
  );
}
