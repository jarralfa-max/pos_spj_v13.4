// SDLC-ORD-007 — armado puro de la evidencia de entrega y de los puntos de
// ubicación. Sin DOM ni red: lo prueba `tests/pwa/delivery_evidence.test.mjs`.
//
// Decisiones del responsable: PIN de 4 dígitos si el pedido supera el monto
// configurado por la sucursal (el servidor decide y lo indica con `pinRequired`),
// y posición del repartidor durante toda la ruta.

// Debe coincidir con `DriverLocationPolicy` (backend/domain/orders_delivery/policies/delivery_proof_policy.py).
// Sin separadores numéricos (`60_000`): los navegadores viejos de los teléfonos
// de reparto no los entienden.
export const LOCATION_INTERVAL_MS = 60000;
export const ROUTE_STATUSES = new Set([
  "DISPATCHED", "IN_TRANSIT", "ARRIVED", "DELIVERY_ATTEMPT", "RETURNING",
]);

export function isOnRoute(jobs) {
  return (jobs || []).some((job) => ROUTE_STATUSES.has(job.status));
}

export function normalizePin(value) {
  const pin = String(value ?? "").trim();
  return /^\d{4}$/.test(pin) ? pin : null;
}

// `position` es un GeolocationPosition (o null si no hubo permiso/señal).
export function coordinatesOf(position) {
  const coords = position?.coords;
  if (!coords || !Number.isFinite(coords.latitude) || !Number.isFinite(coords.longitude))
    return { latitude: null, longitude: null, accuracyMeters: null };
  return {
    latitude: coords.latitude, longitude: coords.longitude,
    accuracyMeters: Number.isFinite(coords.accuracy) ? Math.round(coords.accuracy) : null,
  };
}

export function buildAttemptBody({ successful, recipientName = null, failureReason = null,
  deliveryPin = null, position = null, notes = null }) {
  const { latitude, longitude } = coordinatesOf(position);
  return {
    successful, recipientName: successful ? recipientName : null,
    signatureReference: null, photoReference: null,
    // El servidor ya no cree este booleano; verifica `deliveryPin`.
    pinVerified: false,
    deliveryPin: successful ? normalizePin(deliveryPin) : null,
    latitude, longitude, notes, failureReason: successful ? null : failureReason,
  };
}

// null si no hay coordenadas: no se encola un punto vacío.
export function buildLocationBody(position) {
  const { latitude, longitude, accuracyMeters } = coordinatesOf(position);
  if (latitude === null) return null;
  return { latitude, longitude, accuracyMeters };
}

// Pide la posición sin bloquear: sin soporte, sin permiso o sin señal → null.
export function currentPosition(geolocation, { timeoutMs = 8000 } = {}) {
  if (!geolocation?.getCurrentPosition) return Promise.resolve(null);
  return new Promise((resolve) => {
    geolocation.getCurrentPosition(resolve, () => resolve(null),
      { enableHighAccuracy: true, timeout: timeoutMs, maximumAge: 30000 });
  });
}
