# n45rwthw Helm Chart

Ez a Helm chart telepíti a kétszintű webalkalmazást (Nginx frontend, Python Flask backend, Python load generator és HPA) a megadott névtérbe (`n45rwt`).

## Paraméterek

Minden fő beállítás a `values.yaml` fájlban módosítható:
- `python.image.repository` / `python.image.tag` (`andrasthetoaster/python-homework:1.0`)
- `python.replicas`, `python.service.port` (`5050`), `python.resources.*`, `python.hpa.*` (`minReplicas: 2`, `maxReplicas: 5`, `targetCPUUtilizationPercentage: 50`)
- `nginx.replicas`, `nginx.pageTitle`, `nginx.service.nodePort` (`32456`), `nginx.resources.*`
- `loadGenerator.replicas`, `loadGenerator.resources.*`, `loadGenerator.config.*` (`requestInterval: 1`, `computeDuration: 5`, `concurrentRequests: 3`)

A `checksum/config` annotációnak köszönhetően ConfigMap-módosítás (`helm upgrade`) esetén az Nginx és a load-generator Podok automatikusan újraindulnak.

## Használat

Validálás: `helm lint helm/n45rwthw`

Telepítés vagy frissítés a gyökérmappából: `./deploy.sh`

Eltávolítás: `helm uninstall webapp -n n45rwt`
