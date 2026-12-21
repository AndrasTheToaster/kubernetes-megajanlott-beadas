# Többszintű felhőnatív webalkalmazás Kubernetes környezetben

**Név:** Vashegyi András | **Neptun:** N45RWT  
**Kubernetes névtér:** `n45rwt`  
**Docker Hub image:** `andrasthetoaster/python-homework` (`1.0`, `2.0`)  
**Helm chart:** `n45rwthw`

---

## 0. A feladat áttekintése

### 0.1. Rövid összefoglaló

A feladat célja egy kétszintű (two-tier) webalkalmazás megtervezése, konténerizálása, majd Kubernetes klaszterre történő telepítése és automatizálása volt. A munkát a tárgyhoz biztosított közös Kubernetes klaszteren végeztem el. Bár a feladatkiírás néhány táblázata és példája `webapp` névteret említ, a 10.3-as kötelező technikai megkötések alapján minden erőforrást a saját Neptun-kódom kisbetűs változatáról elnevezett `n45rwt` névtérben (RFC 1123 kompatibilisen), a Helm chartot pedig `n45rwthw` néven készítettem el.

A megoldásomat a következő fő komponensekre bontottam:
* **Nginx frontend (`nginx-frontend`):** A hivatalos `nginx:stable-alpine` image-et használja, kiszolgál egy egyszerű HTML felületet, illetve reverse proxyként továbbítja az `/api/*` és `/health` kéréseket a Python backend felé a belső Kubernetes Service DNS segítségével (`NodePort: 32456`). A konfiguráció és a weboldal ConfigMapből érkezik.
* **Python backend (`python-backend`):** Flask alapú HTTP API, amely négy végpontot valósít meg (`/api/message`, `/api/info`, `/api/compute`, `/health`). A `ClusterIP` típusú Service (`5050`-es port) mögött fut, kezdetben 2 replikával, amelyet a Horizontal Pod Autoscaler (HPA) 2 és 5 replika között skáláz a CPU-kihasználtság alapján (`50%` célérték).
* **Python load generator (`python-load-generator`):** Ugyanazt a Docker image-et használja, mint a backend, azonban `APP_MODE=load-generator` környezeti változóval indul el. A `load-generator-config` ConfigMap paraméterei alapján periodikusan párhuzamos terhelést küld közvetlenül a backend Service felé.
* **Helm chart és `deploy.sh`:** A feladat végén az összes Kubernetes erőforrást becsomagoltam a `n45rwthw` Helm chartba, továbbá készítettem egy `deploy.sh` szkriptet az automatizált telepítéshez és frissítéshez.

### 0.2. Architektúra diagram

~~~text
[ Böngésző / HTTP Kliens ]
            |  Külső elérés (NodePort: 32456)
            v
+---------------------------------------------+
| Nginx Frontend (Deployment: 1 replika)      | <-- ConfigMap (nginx-config)
| nginx:stable-alpine                         |
+---------------------------------------------+
            |  HTTP kérések Service DNS-en (http://python-backend:5050)
            v
+---------------------------------------------+
| Python Backend (ClusterIP: 5050 -> 5000)    |
| Deployment: 2–5 replika <-- HPA (50% CPU)   |
+---------------------------------------------+
            ^  Belső HTTP kommunikáció (/api/compute)
            |
+---------------------------------------------+
| Python Load Generator (Deployment: 1 rep)   | <-- ConfigMap (load-generator-config)
| python-homework (APP_MODE=load-generator)   |
+---------------------------------------------+
~~~

---

## 1. Környezet és klaszter előkészítése

Első körben SSH-val csatlakoztam a tárgyhoz biztosított jump szerverre (`kube@<JUMP_SERVER_IP>`), majd leellenőriztem a klaszter állapotát, a `metrics-server` és a Helm elérhetőségét, továbbá a már foglalt NodePortokat, hogy elkerüljem a portütközéseket a többi hallgatóval:

~~~bash
kubectl get nodes -o wide
kubectl get svc -A -o custom-columns="NAMESPACE:.metadata.namespace,NAME:.metadata.name,TYPE:.spec.type,PORTS:.spec.ports[*].nodePort"
kubectl top nodes
helm version
~~~

A vizsgálat alapján a klaszter 5 Ready állapotú node-ból állt (`master` + `node-1`–`node-4`), a `metrics-server` és a `Helm v3.22.2` is működött. A többi hallgató által használt portok alapján az alábbi szabad portokat választottam:
* **Backend `ClusterIP` Service port:** `5050`
* **Frontend `NodePort` Service port:** `32456`

Mivel a jump szerveren nincs Docker telepítve, a saját gépemen (WSL 2 + Docker Desktop) építettem meg az image-eket, és a Docker Hubra (`andrasthetoaster/python-homework`) töltöttem fel őket, ahonnan a klaszter node-jai le tudják húzni.

---

## 2. Python alkalmazás, Docker image és Nginx fájlok

### 2.1. Python backend és load generator (`python-app/`)

A kiírásnak megfelelően a backend és a terhelésgenerátor ugyanabban az `app.py` forrásfájlban került megvalósításra, az üzemmódot pedig az `APP_MODE` környezeti változó (`server` vagy `load-generator`) választja ki:
* **`server` mód:** Elindítja a Flask szervert az `5000`-es porton. Megvalósítja az `/api/message`, az `/api/info` (dinamikus `socket.gethostname()` válasszal), az `/api/compute` (prímszám-számítás maximum 15 másodperces korláttal), illetve a `/health` (HTTP 200) végpontokat.
* **`load-generator` mód:** Beolvassa a konfigurációt a környezeti változókból (`BACKEND_URL`, `REQUEST_INTERVAL`, `COMPUTE_DURATION`, `CONCURRENT_REQUESTS`), majd `concurrent.futures.ThreadPoolExecutor` segítségével végtelen ciklusban párhuzamos kéréseket küld a backend `/api/compute` végpontjára, és naplózza az eredményeket, illetve az esetleges hibákat.

*(Megjegyzés: a repóban jelenleg található `python-app/app.py` és `nginx/index.html` már a 8. fejezetben elvégzett frissítések utáni, `2.0`-s állapotot tartalmazza.)*

### 2.2. Docker image elkészítése és feltöltése

A `python-app/Dockerfile` a hivatalos `python:3.11-slim` alapimage-re épül, telepíti a `requirements.txt` függőségeit (`flask==3.0.3`, `requests==2.32.3`), bemásolja az `app.py` fájlt és publikálja az `5000`-es portot.

~~~bash
docker build -t andrasthetoaster/python-homework:1.0 ./python-app
docker push andrasthetoaster/python-homework:1.0
~~~

### 2.3. Nginx frontend fájlok (`nginx/`)

Az `nginx/index.html` oldal megjeleníti az alkalmazás nevét és gombokat biztosít az `/api/message`, `/api/info`, `/api/compute` és `/health` végpontok meghívásához. Az `nginx/nginx.conf` reverse proxyként továbbítja az API és health kéréseket a `http://python-backend:5050` Service DNS címre, így nem tartalmaz bedrótozott Pod IP-címeket.

---

## 3. Kubernetes telepítés (Deploymentek, Service-ek, ConfigMapek)

A Helm csomagolás előtt célszerűnek találtam minden erőforrást külön YAML manifestként elkészíteni a `k8s/` könyvtárban, majd a jump szerverre másolva telepíteni őket:

* `00-namespace.yaml` → `n45rwt` névtér
* `01-python-deployment.yaml` → `python-backend` Deployment (2 replika, `APP_MODE=server`, `/health` readiness és liveness probe, CPU `100m/500m`, memória `128Mi/256Mi`)
* `02-python-service.yaml` → `python-backend` `ClusterIP` Service (`5050 -> 5000`)
* `03-nginx-configmap.yaml` → `nginx-config` ConfigMap (`nginx.conf` és `index.html`)
* `04-nginx-deployment.yaml` → `nginx-frontend` Deployment (1 replika, `nginx:stable-alpine`, `subPath` ConfigMap mount, CPU `50m/250m`, memória `64Mi/128Mi`)
* `05-nginx-service.yaml` → `nginx-frontend` `NodePort` Service (`80 -> 32456`)
* `06-load-generator-configmap.yaml` → `load-generator-config` ConfigMap
* `07-load-generator-deployment.yaml` → `python-load-generator` Deployment (1 replika, `APP_MODE=load-generator`, `envFrom`, CPU `50m/200m`, memória `64Mi/128Mi`)
* `python-hpa.yaml` → `python-hpa` (`autoscaling/v2`, 2–5 replika, 50% CPU cél)

A manifestek alkalmazása és az erőforrások ellenőrzése:

~~~bash
kubectl apply -f k8s/
kubectl get all -n n45rwt
kubectl get cm -n n45rwt
kubectl get hpa -n n45rwt
~~~

### Végpontok és frontend tesztelése

Az alkalmazás böngészőből történő eléréséhez SSH port-forwardot nyitottam a klaszter egyik worker node-jára (`ssh -i ~/kulcs.pem -L 32456:10.254.2.85:32456 kube@<JUMP_SERVER_IP>`), így a `http://localhost:32456` címen tesztelni tudtam az Nginx felületet és a backend kommunikációt:

![Működő Nginx frontend és backend válasz](screenshots/frontend_1.png)

Ezután terminálból is kipróbáltam mind a négy végpontot. Az `/api/info` többszöri meghívásával jól látható, hogy a Kubernetes Service elosztja a kéréseket a backend replikák között, mivel különböző Pod hostname-ek (`jxd4w`, `bj2f2`, `6vqv5`) jelentek meg a válaszokban:

~~~bash
curl -s http://10.254.2.85:32456/api/message && echo ""
for i in 1 2 3 4 5 6; do curl -s http://10.254.2.85:32456/api/info && echo ""; done
curl -s "http://10.254.2.85:32456/api/compute?seconds=2" && echo ""
curl -s http://10.254.2.85:32456/health && echo ""
~~~

![API végpontok tesztelése és több különböző backend hostname](screenshots/hpa_scale_up.png)

---

## 4. Terhelésgenerálás (Load Generator) és kísérletek

A terhelésgenerátor paramétereit a `load-generator-config` ConfigMap tartalmazza, amelyeket a Deployment `envFrom` segítségével ad át környezeti változóként a konténernek:

| Paraméter | Szerepe | Kiinduló érték |
| :--- | :--- | :---: |
| `BACKEND_URL` | A Python backend Service DNS címe | `http://python-backend:5050` |
| `REQUEST_INTERVAL` | Kéréskötegek közötti várakozási idő (mp) | `1` |
| `COMPUTE_DURATION` | Prímszám-számítás időtartama kérésenként (mp) | `5` |
| `CONCURRENT_REQUESTS` | Egyidejű párhuzamos kérések száma kötegenként | `3` |

Mivel a ConfigMapből származó környezeti változók nem frissülnek automatikusan egy már futó konténerben, minden módosítás után újraindítottam a load-generator Deploymentet (`kubectl rollout restart deployment/python-load-generator -n n45rwt`).

A terhelés szabályozhatóságának igazolásához három különböző terhelési szintet mértem:

### 1. Magas terhelés (High load)
Kiinduló paraméterek: `REQUEST_INTERVAL=1`, `COMPUTE_DURATION=5`, `CONCURRENT_REQUESTS=3`. Ez már önmagában erős CPU-terhelést generált a backend Podokon (`58m–344m`, átlagosan `200%` az `50%`-os célhoz képest), így a HPA azonnal elindította a felskálázást egészen a maximum 5 replikáig (lásd az 5. és 6. fejezet képernyőképeit).

### 2. Alacsony terhelés (Low load)
A terhelés visszavételéhez módosítottam a ConfigMapet, majd újraindítottam a load-generatort:

~~~bash
kubectl patch configmap load-generator-config -n n45rwt --type merge \
  -p '{"data":{"REQUEST_INTERVAL":"15","COMPUTE_DURATION":"0.2","CONCURRENT_REQUESTS":"1"}}'
kubectl rollout restart deployment/python-load-generator -n n45rwt
~~~

![Low load ConfigMap módosítás és újraindítás](screenshots/hpa_scale_down_1.png)

Ennek hatására a backend CPU-fogyasztása `1m–9m` közé (`1%/50%`) esett vissza.

### 3. Közepes terhelés (Medium load)
Végül egy köztes beállítással (`REQUEST_INTERVAL=3`, `COMPUTE_DURATION=1`, `CONCURRENT_REQUESTS=2`) ellenőriztem a közepes terhelési szintet:

~~~bash
kubectl patch configmap load-generator-config -n n45rwt --type merge \
  -p '{"data":{"REQUEST_INTERVAL":"3","COMPUTE_DURATION":"1","CONCURRENT_REQUESTS":"2"}}'
kubectl rollout restart deployment/python-load-generator -n n45rwt
sleep 40
kubectl top pods -n n45rwt
kubectl get hpa -n n45rwt
~~~

![Közepes terhelés mérése](screenshots/medium_load.png)

A képernyőképen a `kubectl top pods` `129m` és `139m` pillanatnyi fogyasztást mutat, míg a HPA `98%/50%`-ot jelez: ennek oka, hogy a load generator mindössze 40 másodperccel korábban indult újra, a HPA pedig a `metrics-server` kissé késleltetett mintájából számol. Összességében jól látható a fokozatos különbség a három terhelési szint között (`1%` → `98%` → `200%`).

---

## 5. Erőforrás-monitorozás és limitek

Mindhárom Deployment esetében beállítottam az előírt CPU és memória kéréseket (requests) és korlátokat (limits):

| Komponens | CPU Request | CPU Limit | Memória Request | Memória Limit |
| :--- | :---: | :---: | :---: | :---: |
| `python-backend` | `100m` | `500m` | `128Mi` | `256Mi` |
| `nginx-frontend` | `50m` | `250m` | `64Mi` | `128Mi` |
| `python-load-generator` | `50m` | `200m` | `64Mi` | `128Mi` |

Az erőforrás-fogyasztást a `kubectl top pods -n n45rwt` és a `kubectl top nodes` parancsokkal monitoroztam. A magas terhelésű kísérlet közben készített mérésen (6. fejezet) látható, hogy a `python-backend` Podok fogyasztanak messze a legtöbb CPU-t (`58m–344m`), míg az Nginx (`0m`) és a load generator (`4m`) terhelése elhanyagolható.

### Elméleti kérdések megválaszolása

1. **Mi a különbség a CPU request és a CPU limit között?**  
   CPU request → az a garantált minimum CPU-kapacitás, amelyet a Kubernetes scheduler lefoglal a Pod számára az ütemezéskor, illetve amelyhez a HPA viszonyítja a százalékos kihasználtságot. CPU limit → a felső korlát, amelynél több CPU-időt a konténer még üres node esetén sem használhat fel.
2. **Mi történik, ha egy konténer több CPU-t próbál fogyasztani a limitjénél?**  
   A CPU összenyomható (compressible) erőforrás, ezért a Linux kernel CFS mechanizmusa visszafogja (**CPU throttling**) a konténert. A számítások lassabban futnak tovább, de maga a konténer nem kerül leállításra.
3. **Mi történik, ha egy konténer túllépi a memória limitjét?**  
   A memória nem összenyomható erőforrás, így túllépés esetén a Linux kernel OOM Killer folyamata azonnal leállítja a konténert (**`OOMKilled`**, 137-es kilépési kóddal), majd a kubelet a restartPolicy alapján újraindítja.
4. **Miért fontosak a CPU requestek a HPA szempontjából?**  
   A HPA a százalékos kihasználtságot a `tényleges CPU-fogyasztás / CPU request * 100%` képlettel számítja ki. Abban az esetben ha nincs megadva CPU request, a HPA nem tud viszonyítási alapot képezni (`<unknown>`), és nem képes elvégezni a skálázást.
5. **Melyik komponens fogyasztja a legtöbb CPU-t a magas terhelésű kísérlet során?**  
   A `python-backend` Podok, mivel ezek hajtják végre a számításigényes prímszám-keresést az `/api/compute` végponton, míg az Nginx és a load generator csupán hálózati kéréseket kezel.

---

## 6. Horizontal Pod Autoscaling (HPA)

A `python-hpa` (`autoscaling/v2`) a `python-backend` Deployment replikaszámát szabályozza `minReplicas: 2` és `maxReplicas: 5` között, `50%`-os átlagos CPU-kihasználtsági célértékkel.

### A CPU request, a kihasználtság és a HPA skálázás kapcsolata
Mivel a backend Podok CPU requestje `100m`, az `50%`-os cél Podonként `50m` átlagos fogyasztásnak felel meg. Ha a terhelés ennél magasabb (például `200m`, azaz `200%`), a HPA új replikákat indít a terhelés szétosztása érdekében, de a `maxReplicas: 5` korlátot nem lépi túl (`ScalingLimited: TooManyReplicas`). Ha a terhelés tartósan a küszöb alá csökken, a Kubernetes az alapértelmezett 5 perces leskálázási stabilizációs ablak lejárta után automatikusan visszacsökkenti a replikák számát `minReplicas: 2`-re.

### B kísérlet – Felskálázás (High load)
Magas terhelés mellett a `kubectl top pods`, `kubectl top nodes`, `kubectl get hpa` és `kubectl describe hpa python-hpa -n n45rwt` parancsokkal rögzítettem a felskálázást. Az események között jól látszik a `SuccessfulRescale` (`New size: 4`, majd `New size: 5`), továbbá a `TooManyReplicas` feltétel, amely igazolja az 5-ös felső korlát betartását. A lista elején látható `FailedGetResourceMetric` figyelmeztetések az indulást követő első ~30–45 másodpercben teljesen normálisak, amíg az új Podok elérik a `Ready` állapotot és a `metrics-server` összegyűjti az első metrikamintákat:

![CPU fogyasztás és HPA felskálázás 5 replikára](screenshots/hpa_scale_up_2.png)

### A és C kísérlet – Leskálázás és minimum replikaszám (Low load)
A 4. fejezetben bemutatott Low load beállítás után megvártam a stabilizációs ablak leteltét. A kimeneten látható, hogy a CPU-kihasználtság `1%/50%`-ra csökkent, a HPA visszavette a kívánt replikaszámot `2`-re, a három felesleges backend Pod pedig `Terminating` állapotba került:

![HPA leskálázás 2 replikára](screenshots/hpa_scale_down_3.png)

---

## 7. Hibatűrés és automatikus helyreállás

A hibatűrés igazolásához manuálisan töröltem egy-egy futó Podot mind a Python backendből, mind az Nginx frontendből, majd ellenőriztem az automatikus újraindulást és az alkalmazás elérhetőségét.

### 7.1. Python backend helyreállása

~~~bash
PY_POD=$(kubectl get pods -n n45rwt -l app=python-backend -o jsonpath='{.items[0].metadata.name}')
echo "Törölt Python Pod: $PY_POD"
kubectl delete pod $PY_POD -n n45rwt
sleep 10
kubectl get pods -n n45rwt -l app=python-backend
kubectl get hpa -n n45rwt
curl -s http://10.254.2.85:32456/api/info && echo ""
~~~

![Python backend Pod törlése és automatikus pótlása](screenshots/Python_recovery_1.png)

A `python-backend-7d759fb98f-9nc4z` Pod törlése után a Kubernetes azonnal létrehozta a `python-backend-7d759fb98f-9b97v` csere-Podot, a HPA továbbra is 2 replikát tartott fenn, a `curl` hívás pedig már az új Podtól kapott választ.

### 7.2. Nginx frontend helyreállása

~~~bash
NGINX_POD=$(kubectl get pods -n n45rwt -l app=nginx-frontend -o jsonpath='{.items[0].metadata.name}')
echo "Törölt Nginx Pod: $NGINX_POD"
kubectl delete pod $NGINX_POD -n n45rwt
sleep 8
kubectl get pods -n n45rwt -l app=nginx-frontend
curl -s http://10.254.2.85:32456/api/message && echo ""
~~~

![Nginx Pod törlése és helyreállása](screenshots/hpa_scale_down_2.png)

A `nginx-frontend-6bfff64bd5-xgqvz` törlése után pár másodperc alatt elindult a `nginx-frontend-6bfff64bd5-8pftx` Pod, és a frontend újra kiszolgálta a kéréseket.

### 7.3. Elméleti magyarázat

* **Deployment szerepe →** Deklaratívan leírja az alkalmazás kívánt állapotát (image, környezeti változók, erőforrások, replikaszám), kezeli a ReplicaSeteket, és biztosítja a leállásmentes gördülő frissítéseket (rolling update) és visszaállításokat.
* **ReplicaSet szerepe →** Folyamatosan figyeli a futó Podok számát, és garantálja, hogy minden pillanatban pontosan a kívánt darabszámú egészséges Pod fusson.
* **Service szerepe →** Állandó hálózati végpontot (virtuális IP és belső DNS név) biztosít a változó IP-című Podok elé, továbbá terheléselosztást végez a `Ready` állapotú példányok között.
* **Miért nem töri el véglegesen az alkalmazást egy Pod törlése? →** Mert a ReplicaSet azonnal észleli a kívánt és a tényleges állapot közötti eltérést és új Podot indít, miközben a Service automatikusan eltávolítja a törölt Podot az endpoints listából és az élő példányokra irányítja a forgalmat.
* **Mi történik a HPA replikaszámával egy Python Pod törlésekor? →** A HPA kívánt replikaszáma (`REPLICAS`) változatlan marad; a törölt Podot a ReplicaSet azonnal pótolja, a HPA pedig a következő mérési ciklusban továbbra is az átlagos CPU-terhelés alapján dönt.

---

## 8. Konfiguráció- és alkalmazásfrissítések

### 8.1. Nginx konfiguráció (HTML oldal) frissítése

Módosítottam az `nginx/index.html` címsorát `v2 - Updated via ConfigMap` szövegre, újrageneráltam a `03-nginx-configmap.yaml` fájlt, majd alkalmaztam a klaszteren. Mivel a fájlok `subPath`-tal vannak becsatolva, a változás érvénybe léptetéséhez újraindítottam az Nginx Deploymentet:

~~~bash
kubectl apply -f k8s/03-nginx-configmap.yaml
kubectl rollout restart deployment/nginx-frontend -n n45rwt
kubectl rollout status deployment/nginx-frontend -n n45rwt
curl -s http://10.254.2.85:32456/ | grep "<h1>"
~~~

![Nginx ConfigMap frissítése és ellenőrzése](screenshots/Ngnix_update_1.png)

A `curl` kimenet igazolja, hogy a weboldal az Nginx image újraépítése nélkül frissült.

### 8.2. Python alkalmazás frissítése (`1.0` -> `2.0` Rolling Update)

Módosítottam a `python-app/app.py` fájlban az `/api/message` válaszszövegét (`Hello from Python v2.0 (Rolling Update)!`), majd `2.0` taggel új Docker image-et buildeltem és feltöltöttem Docker Hubra (`andrasthetoaster/python-homework:2.0`). Ezután a `python-backend` Deploymentet frissítettem az új image-re:

~~~bash
kubectl set image deployment/python-backend python-backend=andrasthetoaster/python-homework:2.0 -n n45rwt
kubectl set env deployment/python-backend APP_VERSION=2.0 -n n45rwt
kubectl rollout status deployment/python-backend -n n45rwt
kubectl rollout history deployment/python-backend -n n45rwt
curl -s http://10.254.2.85:32456/api/message && echo ""
curl -s http://10.254.2.85:32456/api/info && echo ""
~~~

![Python 2.0 gördülő frissítés (Rolling Update)](screenshots/rolling_update.png)

A kimeneten követhető, ahogy a Kubernetes fokozatosan cserélte le a régi Podokat (`0/5 -> 1/5 -> 3/5 -> 4/5 -> successfully rolled out`) szolgáltatáskiesés nélkül, a végpontok pedig már az új üzenetet és a `"version": "2.0"` értéket adták vissza.

### 8.3. Load-generator konfiguráció frissítése
A terhelésgenerátor ConfigMapjének módosítását, a Deployment újraindítását, valamint a CPU-fogyasztásra és a HPA-ra gyakorolt hatását a 4. és 6. fejezetben (Low, Medium és High load kísérletek) részletesen demonstráltam.

---

## 9. Helm chart és automatizált telepítés

A feladat utolsó részében az összes Kubernetes erőforrást becsomagoltam a `helm/n45rwthw/` Helm chartba, így a telepítés, frissítés és eltávolítás egységesen és paraméterezhetően kezelhető.

* Minden lényeges paraméter (image repository és tag, replikaszámok, portok, CPU/memória requestek és limitek, HPA küszöbök, load-generator beállítások, illetve a HTML címsor) a `values.yaml` fájlból vezérelhető, a sablonokban nincsenek bedrótozott értékek.
* A névtér (`n45rwt`) nem része a chart sablonjainak, hanem a Helm `--create-namespace` kapcsolójával hozható létre üres klaszteren.
* Az `nginx-deployment.yaml` és a `load-generator-deployment.yaml` sablonok `checksum/config` annotációt tartalmaznak, amelynek előnye, hogy `helm upgrade` során ConfigMap-változás esetén a Podok automatikusan újraindulnak kézi `rollout restart` nélkül.
* A gyökérmappában lévő `deploy.sh` szkript ellenőrzi a Helm meglétét, meglévő release esetén frissít (`upgrade`), ellenkező esetben telepít (`install`), majd kiírja a release állapotát.

### A – Chart validálása (`helm lint`)

~~~bash
helm lint ./helm/n45rwthw
~~~

![Helm lint ellenőrzés](screenshots/helm_lint.png)

### B – Kubernetes erőforrások renderelése (`helm template`)

~~~bash
helm template webapp ./helm/n45rwthw --namespace n45rwt
~~~

![Helm template kimenet 1](screenshots/helm_template_1.png)
![Helm template kimenet 2](screenshots/helm_template_2.png)

### C és D – Telepítés (`./deploy.sh`) és a release vizsgálata

A korábban kézzel felrakott erőforrások eltávolítása után a `./deploy.sh` szkripttel telepítettem az alkalmazást, majd ellenőriztem a release és a klaszter állapotát:

~~~bash
./deploy.sh
helm list -n n45rwt
helm status webapp -n n45rwt
helm get values webapp -n n45rwt
kubectl get all,cm,hpa -n n45rwt
~~~

![Helm telepítés és státusz 1](screenshots/helm_install_1.png)
![Helm telepítés és státusz 2](screenshots/helm_install_2.png)

*(A `helm get values` azért adott `null` értéket, mert a telepítés közvetlenül a chart alapértelmezett `values.yaml` fájljával történt, parancssori `--set` felülírás nélkül.)*

### E – Konfiguráció módosítása és frissítés (`helm upgrade`)

A `helm/n45rwthw/values.yaml` fájlban átírtam a `requestInterval` értékét `1`-ről `4`-re és a `pageTitle` értékét `(Helm v2 - Upgraded)` szövegre, majd újra lefuttattam a `./deploy.sh` szkriptet:

~~~bash
sed -i 's/requestInterval: 1/requestInterval: 4/' helm/n45rwthw/values.yaml
sed -i 's/(Helm v1)/(Helm v2 - Upgraded)/' helm/n45rwthw/values.yaml
./deploy.sh
helm list -n n45rwt
kubectl get cm load-generator-config -n n45rwt -o yaml | grep REQUEST_INTERVAL
curl -s http://10.254.2.85:32456/ | grep "<h1>"
~~~

![Helm upgrade és ellenőrzés](screenshots/helm_upgrade_1.png)

A kimeneten látható, hogy a szkript felismerte a meglévő release-t, `REVISION: 2`-re frissítette, az új `REQUEST_INTERVAL: "4"` és az új HTML címsor pedig azonnal érvénybe lépett a futó alkalmazásban. *(A repóba a kiírásnak megfelelő eredeti `requestInterval: 1` és `(Helm v1)` kezdőértékek kerültek visszaállításra.)*

### F – Alkalmazás eltávolítása (`helm uninstall`)

~~~bash
helm uninstall webapp -n n45rwt
kubectl get all,hpa -n n45rwt
kubectl get ns n45rwt
~~~

![Helm uninstall eredménye](screenshots/helm_uninstall.png)

A `helm uninstall` parancs eltávolítja a release által kezelt összes Kubernetes erőforrást (mindhárom Deploymentet és a hozzájuk tartozó Podokat/ReplicaSeteket, a két Service-t, a két ConfigMapet és a HPA-t). Maga a `n45rwt` névtér nem része a chartnak, ezért a `helm uninstall` nem törli el (akkor sem törölné, ha a `--create-namespace` kapcsoló hozta volna létre); így a `./deploy.sh` futtatásával az alkalmazás bármikor újra telepíthető.

---

## 10. Teszteredmények összefoglalása

Az alábbi táblázat összefoglalja a kiírásban szereplő 16 kötelező teszteset teljesítését és azok helyét a dokumentációban:

| # | Teszt | Elvárt eredmény | Fejezet |
| :---: | :--- | :--- | :---: |
| 1 | Frontend elérése | Nginx visszaadja a HTML oldalt (`localhost:32456`) | 3 |
| 2 | `/api/message` hívása | Python JSON üzenetet ad vissza | 3 |
| 3 | `/api/info` többszöri hívása | Több különböző backend hostname látható | 3 |
| 4 | `/api/compute` hívása | CPU-intenzív prímszám-számítás lefut | 3 |
| 5 | Backend replikák vizsgálata | Legalább 2 Python Pod fut | 3, 6 |
| 6 | Erőforrás-fogyasztás | CPU és memória metrikák (`kubectl top`) elérhetők | 5, 6 |
| 7 | Terhelés növelése | Python CPU-kihasználtság jelentősen nő | 4, 6 |
| 8 | HPA felskálázás | Python replikák 5-ig nőnek, feljebb nem mennek | 6 |
| 9 | Terhelés csökkentése | Python replikák visszaállnak 2-re | 4, 6 |
| 10 | Python Pod törlése | Kubernetes automatikusan csere-Podot indít | 7.1 |
| 11 | Nginx Pod törlése | Kubernetes automatikusan csere-Podot indít | 7.2 |
| 12 | ConfigMap módosítása | Frissített HTML és load-generator értékek érvényesülnek | 4, 8.1 |
| 13 | Python image frissítése | Gördülő frissítés (`1.0 -> 2.0`) leállás nélkül | 8.2 |
| 14 | Telepítés Helmmel | `./deploy.sh` minden erőforrást létrehoz (`REVISION: 1`) | 9 (C–D) |
| 15 | Frissítés Helmmel | `values.yaml` + `./deploy.sh` frissít (`REVISION: 2`) | 9 (E) |
| 16 | Eltávolítás Helmmel | `helm uninstall` eltávolítja a release erőforrásait | 9 (F) |
