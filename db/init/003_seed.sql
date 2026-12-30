-- Deterministic synthetic seed rows. No personal data.
INSERT INTO legacy_trips (trip_id, shipment_ref, payload) VALUES
    ('trip-dst-gap', 'shipment-0000', '{"trip_id":"trip-dst-gap","shipment_ref":"shipment-0000","legs":[{"mode":"rail","from_lat_e6":41878100,"from_lon_e6":-87629600,"to_lat_e6":41978100,"to_lon_e6":-87629600,"depart_local":"2026-03-08 02:30","zone":"America/Chicago","fare_amount":"12.345","currency":"usd","legacy_distance":"11.1 km"}]}'::jsonb),
    ('trip-dst-fold', 'shipment-0001', '{"trip_id":"trip-dst-fold","shipment_ref":"shipment-0001","legs":[{"mode":"bus","from_lat_e6":51507400,"from_lon_e6":-127800,"to_lat_e6":51557400,"to_lon_e6":-127800,"depart_local":"2026-10-25 01:30","zone":"Europe/London","fare_amount":"3.50","currency":"GBP","legacy_distance":"5.6 km"}]}'::jsonb)
ON CONFLICT (trip_id) DO NOTHING;
