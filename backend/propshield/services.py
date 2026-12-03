"""Integration boundary: production spatial/risk modules are injected, never fabricated."""
import asyncio
import csv
import io
from typing import Protocol
import httpx
from pydantic import ValidationError
from .models import Building, Coordinates, Property, Scores, Action

MAX_BYTES = 2 * 1024 * 1024

class ServiceError(Exception):
    pass

class CensusGeocoder:
    async def lookup(self, address):
        try:
            async with httpx.AsyncClient(timeout=15) as client:
                response = await client.get(
                    'https://geocoding.geo.census.gov/geocoder/locations/onelineaddress',
                    params={'address': address, 'benchmark': 'Public_AR_Current', 'format': 'json'})
                response.raise_for_status()
                matches = response.json()['result']['addressMatches']
                if len(matches) != 1:
                    raise ServiceError('Address has no unique Census match; provide verified coordinates.')
                point = matches[0]['coordinates']
                return Coordinates(lat=point['y'], lng=point['x'])
        except (httpx.HTTPError, KeyError, TypeError, ValueError) as exc:
            raise ServiceError('Census geocoding unavailable or returned an invalid response.') from exc

class RiskProvider(Protocol):
    async def evaluate(self, coordinates: Coordinates, building: Building, address: str = '') -> dict:
        """Return spatial_metrics, risk_scores, capex_mitigation_actions, provenance.

        `address` lets the engine add state-specific notes (e.g. California).

        Adapter owns source coverage checks and deterministic scoring. Raise ServiceError
        when required layers or building inputs are unavailable. No fabricated defaults.
        """
        ...

class UnavailableRiskProvider:
    async def evaluate(self, coordinates, building, address=''):
        raise ServiceError('Muse spatial_lookup and Claude risk_engine are not connected; risk assessment pending.')

def parse_csv(raw):
    if len(raw) > MAX_BYTES:
        raise ValueError('CSV exceeds 2 MiB')
    try:
        reader = csv.DictReader(io.StringIO(raw.decode('utf-8-sig')), strict=True)
        headers = reader.fieldnames
        allowed = {'property_id', 'property_name', 'address', 'lat', 'lng',
                   'building_type', 'year_built', 'stories', 'total_sqft', 'replacement_cost_usd'}
        if not headers or 'address' not in headers:
            raise ValueError('CSV must contain an address column')
        if len(headers) != len(set(headers)) or set(headers) - allowed:
            raise ValueError('Duplicate or unsupported CSV columns')
        properties = []
        for rownum, row in enumerate(reader, 2):
            if len(properties) >= 500:
                raise ValueError('Maximum 500 properties per upload')
            if None in row or any(v is None for v in row.values()):
                raise ValueError('Row %s has an incorrect number of columns' % rownum)
            row = {k: v.strip() for k, v in row.items()}
            try:
                lat, lng = row.get('lat'), row.get('lng')
                if bool(lat) != bool(lng):
                    raise ValueError('lat and lng must be provided together')
                attrs = {k: row[k] for k in Building.model_fields if row.get(k)}
                properties.append(Property(
                    property_id=row.get('property_id') or 'PROP-%03d' % (rownum - 1),
                    property_name=row.get('property_name') or row['address'], address=row['address'],
                    coordinates=Coordinates(lat=lat, lng=lng) if lat else None,
                    building_attributes=Building(**attrs)))
            except (ValueError, ValidationError) as exc:
                raise ValueError('Invalid CSV row %s: %s' % (rownum, exc)) from exc
        if not properties:
            raise ValueError('CSV contains no properties')
        if len({p.property_id for p in properties}) != len(properties):
            raise ValueError('Duplicate property IDs')
        return properties
    except (UnicodeError, csv.Error) as exc:
        raise ValueError('Expected a valid UTF-8 CSV') from exc

async def analyze(properties, geocoder, provider):
    semaphore = asyncio.Semaphore(5)
    async def one(prop):
        async with semaphore:
            if prop.coordinates is None:
                try:
                    prop.coordinates = await geocoder.lookup(prop.address)
                    prop.provenance['geocoding'] = 'US Census Public_AR_Current; address-range interpolation, not a surveyed building location'
                except ServiceError as exc:
                    prop.status = 'error'
                    prop.warnings.append(str(exc))
                    return prop
            else:
                prop.provenance['geocoding'] = 'User-supplied coordinates; not independently verified'
            try:
                result = await provider.evaluate(prop.coordinates, prop.building_attributes, address=prop.address)
                # Merge provenance so the geocoding disclosure is never overwritten by the provider's.
                provenance = {**prop.provenance, **result.get('provenance', {})}
                # Validate the complete result atomically before marking it evaluated.
                return Property.model_validate({**prop.model_dump(), **result, 'provenance': provenance,
                                                'status': 'evaluated'})
            except ServiceError as exc:
                prop.warnings.append(str(exc))
                return prop
    return await asyncio.gather(*(one(p) for p in properties))
