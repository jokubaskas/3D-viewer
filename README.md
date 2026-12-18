# Atea 3D Matuoklis

Fotogrametrijos 3D modelių kūrimo, peržiūros ir matavimo programa. Matavimai vyksta naršyklėje; 3D modeliai iš drono nuotraukų kuriami jūsų serveryje su [OpenDroneMap](https://opendronemap.org).

**Greitas startas be diegimo:** atsisiųskite [`release/atea-3d-matuoklis.html`](release/atea-3d-matuoklis.html) ir atidarykite jį dukart spustelėję (Chrome / Edge / Firefox). Viskas viename faile.

## Palaikomi formatai

| Tipas | Formatai |
|---|---|
| Tinklai | **OBJ** (+MTL ir tekstūros), **GLB / GLTF** (įskaitant Draco, Meshopt), **PLY**, **FBX**, **DAE**, **3MF**, **STL** |
| Taškų debesys | **LAS / LAZ** (su RGB arba intensyvumu), **PLY**, **PCD**, **XYZ / PTS / TXT / CSV** |
| Archyvai | **ZIP** (pvz. OBJ + MTL + tekstūros viename archyve) |

OBJ modeliui pažymėkite kartu `.obj`, `.mtl` ir tekstūrų failus, atidarykite visą aplanką arba nutempkite ZIP.
Georeferencuotos koordinatės (pvz. LKS-94) apdorojamos dvigubu tikslumu – modelis nesubyra ir koordinatės rodomos originalios.

## Įrankiai

| Klavišas | Įrankis | Ką pateikia |
|---|---|---|
| `D` | Atstumas | 3D atstumas, horizontalus atstumas, aukščių skirtumas, nuolydis |
| `E` | Laužtė | Kelių atkarpų ilgis (3D ir horizontalus), kiekvienos atkarpos ilgis |
| `H` | Aukščių skirtumas | Δ aukštis, horizontalus atstumas, nuolydis % ir ° |
| `K` | Kampas | Erdvinis kampas ir kampas horizontalioje plokštumoje |
| `T` | Taško koordinatės | X, Y, Z originalioje koordinačių sistemoje |
| `A` | Plotas | Horizontalus plotas (m², ha), paviršiaus plotas pagal reljefą, perimetras |
| `V` | Tūris | Pylimas / iškasa / grynasis tūris, masė pagal tankį; pagrindas – plokštuma per kontūrą, žemiausias taškas, vidurkis arba nurodytas aukštis |
| `R` | Aukščio profilis | Reljefo pjūvio grafikas, kilimas / leidimasis, maks. nuolydis, CSV eksportas |
| `S` | Mastelis | Kalibravimas pagal žinomą atstumą (modeliams be georeferencijos) |
| `L` | Išlyginti | Pasuka modelį pagal 3+ taškais pažymėtą žemės plokštumą |
| `C` | Kontrolinis taškas | Modelio ir geodeziškai išmatuoto taško skirtumai ΔX, ΔY, ΔH; RMS; pataisos pritaikymas |

Kiti patogumai:
- **Kalba: LT / EN** – perjungiklis viršutinėje juostoje (pasirinkimas įsimenamas). Vertimai – `src/i18n.en.js`.
- `Enter` / dvigubas spustelėjimas / dešinys pelės klavišas – baigti; `Backspace` – atšaukti tašką; `Esc` – nutraukti.
- Kontūrą galima uždaryti spustelėjus pirmą tašką.
- Prikabinimas prie viršūnių (nustatymuose arba laikant `Alt`).
- Atvaizdavimas: tekstūra, apšviesta, reljefas (pilkas), aukščių spalvos su horizontalėmis.
- Pjūvis pagal aukštį – paslėpti medžius / stogus ir matuoti, kas po jais.
- Vaizdai iš viršaus / priekio / šono, ortografinė projekcija (`O`), dvigubas spustelėjimas – sukimosi centras.
- **Išsaugojimas kompiuteryje** (*Modelis → Išsaugoti kompiuteryje*).
  - Atidarytas 3D modelis išsaugomas kaip **OBJ + tekstūros (ZIP)** su tikromis koordinatėmis: LKS-94 georeferencuotiems modeliams, Z – aukštis, 0,1 mm tikslumu, įskaitant kontrolinių taškų pataisą. Tinka CAD ir GIS programoms.
  - Taip pat galima išsaugoti kaip **GLB** peržiūros programoms. GLB koordinatės santykinės, poslinkis įrašomas šakninio mazgo `extras.atea.offset`.
  - Taškų debesis išsaugomas kaip **LAS** (1 mm tikslumu, su spalvomis).
  - **Ortofoto žemėlapis** – GeoTIFF ortofoto peržiūra ant palydovinio / OSM pagrindo (arba be jo), su permatomumu. Atidaromas iš ODM projekto (mygtukas *Ortofoto*), iš kompiuterio (vienas `.tif` failas per „Atidaryti“ arba nutempus) arba iš portalo. Skaitomos tik matomos dalys pagal mastelį (iš peržiūros lygių, per HTTP Range) – nereikia atsisiųsti viso failo. Palaikomos UTM, LKS-94, WGS84 ir Web Mercator sistemos.
    - Matavimai: **atstumas** (laužtė), **plotas** su perimetru, **taškas** su LKS-94 X / Y ir WGS84 koordinatėmis; po pele rodomos LKS-94 koordinatės. Atstumai ir plotai – tikri, žemės paviršiuje (patikrinta: 100 m × 50 m stačiakampis UTM tinklelyje → 100,03 m ir 5 002,5 m², t. y. tiksliai pagal UTM mastelį; taško LKS-94 koordinatės sutampa su PROJ iki 1 mm).
    - Eksportas: GeoJSON (WGS84) ir CSV (su LKS-94 koordinatėmis).
    - Administratoriui – **Įkelti į portalą klientui**: pasirinktinai perskaičiuojama į LKS-94 su peržiūros lygiais (AI paslauga), sukuriamas „Ortofoto žemėlapis“ ir priskiriamas klientams.
  - Modeliams, sukurtiems „Iš nuotraukų“ (ir projektų sąraše mygtukas *Atsisiųsti*), galima atsisiųsti tikrą ODM **ortofoto**, **DSM**, **DTM** (GeoTIFF), taškų debesį (LAZ) ir originalų ODM 3D modelį. Rastrai gali būti **perskaičiuoti į LKS-94** (EPSG:3346): tai daro AI paslauga su GDAL (`rasterio`), išlaikomas tas pats pikselio dydis, sukuriami peržiūros lygiai. Arba galima atsisiųsti originalią ODM sistemą (WGS84 / UTM).
- **AI skaičiavimų atšaukimas** – transporto paiešką, AI kontūrą ar pokyčių skaičiavimą galima nutraukti mygtuku *Atšaukti* arba `Esc`. AI serveris tada nustoja skaičiuoti ties kita plytele, todėl iškart gali priimti kitą užklausą.
- **Palyginimas su kita data** (*Modelis → Palyginimas su kita data*). Įkeliamas to paties objekto modelis iš kitos datos: ZIP, aplankas ar failas, pvz. kitas ODM projektas. Programa jį padeda pagal koordinates ir tinkleliu palygina abu paviršius. Rezultatai:
  - pridėtas, pašalintas ir grynasis tūris, masė pagal tankį;
  - pokyčių plotai, didžiausias pakilimas ir nusileidimas;
  - spalvotas pokyčių žemėlapis: raudona – pridėta, mėlyna – pašalinta.

  Galima lyginti visą persidengiančią sritį arba pasirinktą *Plotas* / *Tūris* kontūrą. Pokyčiai, mažesni už nejautrumo ribą (numatyta 0,10 m), laikomi fotogrametrijos triukšmu. Patikrinta su pakeistu ODM modeliu: įterpta 157,08 m³ krūva apskaičiuota kaip 157,08 m³, 75,40 m³ duobė – kaip 74,27 m³.
- **PDF ataskaita** (mygtukas *PDF* matavimų skiltyje). Joje gali būti:
  - Atea logotipas, pavadinimas, objektas, autorius ir pastabos;
  - modelio informacija (koordinačių ir aukščių sistema, matmenys);
  - bendras vaizdas ir vaizdas iš viršaus su matavimais, mastelio juosta ir šiaurės rodykle;
  - matavimų suvestinė ir detalės su taškų koordinatėmis;
  - pokyčiai tarp datų su žemėlapiu ir legenda;
  - kontroliniai taškai (RMS) ir AI aptikti objektai.

  Skyrius galima pasirinkti. Šriftas – Inter (SIL OFL 1.1), įterptas su lietuviškomis raidėmis (`src/report/fonts.js`).
- **Žemėlapis po modeliu** (`M` arba mygtukas su žemėlapio ženklu) – palydovinė nuotrauka (Esri), OpenStreetMap arba bet koks XYZ plytelių adresas (`https://…/{z}/{x}/{y}.png`). Žemėlapis dedamas pagal modelio koordinates (LKS-94 arba UTM). Kiekviena plytelė perskaičiuojama iš Web Mercator į modelio sistemą, todėl modelis atsiduria tikroje vietoje. Tikrinant su ODM projektu, žemėlapis nuo modelio buvo pasislinkęs ~4 cm. Galutinį tikslumą lemia pats žemėlapis: palydovinių nuotraukų paklaida dažnai siekia 1–3 m. OpenStreetMap plytelių serveriai reikalauja svetainės adreso (`Referer`), todėl programa jį siunčia (tik adresą, be kelio – `strict-origin-when-cross-origin`); vieno failo versijoje, atidarytoje iš disko (`file://`), adreso nėra ir OSM gali plyteles blokuoti – tada naudokite palydovinę. Žemėlapis dedamas modelio žemės lygyje (2 % žemiausių viršūnių riba), todėl pavieniai triukšmo taškai po žeme nebekelia modelio virš žemėlapio. Žemėlapis plokščias – nuolydžio teritorijoje aukštesnė dalis natūraliai būna virš jo. Permatomumas keičiamas nustatymuose. Modeliams be koordinačių sistemos (pvz. OBJ be `coords.txt`) žemėlapis nerodomas. Reikia interneto ryšio.
- Matavimų eksportas į **CSV** (Excel, lietuviškas formatas), išsaugojimas / įkėlimas **JSON**, ekrano kopija su etiketėmis (`P`).
- Vienetai: m, cm, mm, km, ft; modelio vienetų ir mastelio nustatymai.

## Dirbtinis intelektas (vietinis, nemokamas)

Veikia jūsų serveryje (`deploy/ai`, Docker), be interneto ir be prenumeratų. Abu modeliai – **Apache 2.0** (galima naudoti komerciškai):

| Įrankis | Klavišas | Modelis | Ką daro |
|---|---|---|---|
| **AI kontūras** | `I` | [MobileSAM](https://github.com/ChaoningZhang/MobileSAM) | Spustelite ant krūvos, stogo ar aikštelės – AI apibrėžia kontūrą ir sukuria tūrio (arba ploto) matavimą. ~1 s procesoriumi. |
| **Transporto aptikimas** | `X` | [RF-DETR](https://github.com/roboflow/rf-detr) (Medium, COCO) | Suranda automobilius, sunkvežimius, autobusus (ir pasirinktinai žmones, dviračius…) visame modelyje; sąrašas su LKS-94 koordinatėmis ir CSV (ilgis, plotis, aukštis, kryptis). |

Kaip veikia: naršyklė iš 3D modelio nupiešia vaizdą iš viršaus (kaip ortofoto, ~6 cm/px), AI paslauga grąžina pikselių koordinates,
o programa jas paverčia modelio / LKS-94 koordinatėmis ir aukščiais.
Nustatymuose: AI adresas, ieškomos klasės, patikimumo slenkstis, ką kuria AI kontūras (tūrį ar plotą).

Kaip atmetami klaidingi radiniai: kiekvienam objektui MobileSAM nustato tikslų pasuktą kontūrą, todėl matomi tikri ilgis ir plotis. Netikėtino dydžio objektai (suoliukai, akmenys, šuliniai) atmetami, o klasė (automobilis / sunkvežimis / autobusas) patikslinama pagal ilgį. Programa dar pagal 3D modelį patikrina, ar objektas iškilęs virš aplinkos (≥ 0,5 m), todėl atmetami kelio ženklinimas ir šešėliai. Saulėtą dieną į kontūrą kartais patenka automobilio šešėlis – tada plotis būna keliais dešimtimis cm per didelis.

Pastabos: RF-DETR apmokytas su COCO (ne drono) vaizdais – automobilius iš viršaus randa gerai, bet retesnę techniką (ekskavatorius ir pan.) atpažins tik papildomai apmokius su savais vaizdais.
YOLO (Ultralytics) sąmoningai nenaudojamas dėl AGPL licencijos.

## 3D modelio kūrimas iš drono nuotraukų

Mygtukas **„Iš nuotraukų“** atidaro projekto kūrimo langą:

1. **Nuotraukos** – nutempkite aplanką. Naršyklė perskaito EXIF ir XMP (DJI `drone-dji:`, Anzu Raptor T ir kt. `drone:`) (pirmus ~0,5 MB kiekvienos nuotraukos, 1000 nuotraukų per kelias sekundes) ir parodo:
   RTK FIX / FLOAT dalį, RTK tikslumą (`RtkStdLat/Lon/Hgt`), skrydžio aukštį, GSD, plotą, skrydžio žemėlapį LKS-94 ir įspėjimus.
   DJI Mavic 3T terminės (`_T`) ir priartinimo (`_Z`) nuotraukos praleidžiamos automatiškai. `gcp_list.txt` (jei pridėtas) perduodamas apdorojimui.
   **Peržiūra ir apdorojama sritis.** Iš nuotraukų per kelias sekundes sudėliojamas apytikslis ortofoto. Kiekviena nuotrauka dedama pagal GPS, aukštį virš pakilimo vietos, kameros kryptį (`GimbalYawDegree`) ir objektyvą (35 mm ekvivalentas), po ja rodoma palydovinė nuotrauka.
   Jei visos teritorijos nereikia, pažymėkite sritį (*Žymėti sritį*, taškus galima tempti):
   - variklis (ir ODM) gauna ją kaip `boundary.geojson` ir apkarpo taškų debesį, 3D modelį, DEM bei ortofoto;
   - dar prieš įkėlimą atrenkamos tik nuotraukos, kuriose sritis **aiškiai matosi** (patenka į centrinius 60 % kadro); nuotraukos, kurios sritį tik užkabina kraštu ar visai jos nemato, pritemdomos ir neįkeliamos. Po to patikrinama, kad kiekvieną srities tašką (~400 taškų) matytų bent 5 atrinktos nuotraukos – jei ne, pridedamos artimiausios. Galima pasirinkti ir visas, bent kraštu liečiančias sritį.

   Peržiūroje rodomos tik statmenos nuotraukos (kamera −75°…−90°), kiekviena – tik ten, kur jos centras arčiausiai (mozaika be dubliavimosi; kraštų iškraipymai ir pastatų šonai nerodomi). Jei kameros kryptis įrašyta drono atžvilgiu (kai kurie gamintojai), tai atpažįstama automatiškai. Užvedus pelę ant kadro vietos – RTK, aukštis, kameros posvyris ir kryptis, objektyvas.

   Apdorojimo laikas daugiausia priklauso nuo **nuotraukų skaičiaus**, nes ODM riba apkarpo tik jau sukurtą tankų taškų debesį. Įprastame skrydyje (80 m, 75 % persidengimas) taip naudojama 13–50 % mažiau nuotraukų nei visų liečiančių: kuo mažesnė sritis, tuo daugiau sutaupoma.

   Peržiūra apytikslė: aukštis skaičiuojamas nuo pakilimo vietos, todėl kalvotoje vietovėje mastelis gali skirtis keliais procentais.
2. **Nustatymai** – režimas ir aukščių sistema:
   - **Greitas** ir **Aukšta kokybė** – 3D modelį kuria **Atea variklis** (`deploy/engine`, paslauga `engine`, tik su NVIDIA GPU). Abu režimai sukuria tekstūruotą 3D modelį (GLB ir OBJ), taškų debesį (LAZ), ortofoto, DSM ir DTM (COG, UTM).
     - *Greitas* – peržiūrai lauke: požymiai iki 2048 px, globalus kamerų derinimas (GLOMAP), gylio žemėlapiai ¼ raiškos, tinklas ~8 cm, iki 0,4 mln. trikampių, ortofoto 5 cm/px.
     - *Aukšta kokybė* – požymiai iki 3200 px, nuoseklus kamerų derinimas su GPS ribojimais, gylio žemėlapiai ½ raiškos su geometriniu nuoseklumu, tinklas ~2,5 cm, iki 1,5 mln. trikampių, tekstūra iki 8192 px lapų, ortofoto pagal nuotraukų GSD. Po modelio **automatiškai apmokomas realistiškas vaizdas** (žr. žemiau).
   - **Tik ortofoto** – greitas 2D žemėlapis be 3D modelio (OpenDroneMap `fast-orthophoto`, `skip-3dmodel`, paslauga `nodeodm`): kelis kartus greičiau, mažai RAM; DSM / DTM apytiksliai. Geriausia statmenoms nuotraukoms. Baigus – mygtukas **Ortofoto**.
   - **Atea variklio etapai** (ODM logika; ODM kodas nenaudojamas, OpenMVS (AGPL-3.0) – nekeista atskira programa `/opt/openmvs`, jos šaltinis – [cdcseacave/openMVS v2.3.0](https://github.com/cdcseacave/openMVS/tree/v2.3.0)):
     1. *nuotraukos* – EXIF ir DJI XMP, programos `geo.txt` (perskaičiuoti aukščiai ir RTK tikslumas), vietinis UTM rėmas (kaip ODM `coords.txt`);
     2. *požymiai ir poros* – SIFT (COLMAP / [pycolmap](https://github.com/colmap/colmap), BSD, GPU), poros pagal GPS artumą (be GPS – visos arba iš eilės), geometrinis patikrinimas;
     3. *kamerų padėtys* – COLMAP: *Greitas* – globalus (GLOMAP), *Aukšta kokybė* – nuoseklus su GPS padėtimis kaip ribojimais;
     4. *georeferencija* – Sim3 į UTM pagal GPS (RANSAC riba pagal tikslumą: RTK FIX – centimetrai, be RTK – metrai) arba pagal **kontrolinius taškus** (`gcp_list.txt`, ODM formatas – taškai trianguliuojami iš jų matymų nuotraukose);
     5. *tankus taškų debesis* – OpenMVS DensifyPointCloud (kaip ODM, GPU; „Aukšta kokybė“ – 2048 px, 12 gretimų nuotraukų; `.env` `OPENMVS_CUDA_DEVICE=-2` – procesorius): aukštų pastatų sienos ištisinės nuo žemės iki stogo; jei OpenMVS nepavyksta – COLMAP PatchMatch; pasirinkta sritis (`boundary.geojson`), statistinis triukšmo filtras;
     6. *3D tinklas* – Screened Poisson (PoissonRecon, MIT) su tankio apkirpimu; pašalinami trikampiai be taškų atramos („burbulai“, užlaidos) ir smulkūs atskiri gabalai, supaprastinama;
     7. *tekstūra* – savas tekstūravimas (mvs-texturing logika): kiekvienam trikampiui geriausia nuotrauka pagal matomą plotą (užstojimai – spindulių sekimu), parinkimas išlyginamas tarp kaimynų (mažiau siūlių), nuotraukų iškarpos sudedamos į JPEG lapus;
     8. *ortofoto, DSM, DTM* – tikra ortoprojekcija iš tekstūruoto modelio (pastatai nevirsta, ortofoto tiksliai sutampa su 3D); DTM – iš DSM pašalinus pastatus ir medžius (morfologinis atvėrimas).
   - Rezultatai įrašomi ODM katalogų struktūra (`odm_texturing/odm_textured_model_geo.glb`, `odm_georeferencing/coords.txt`, `…/odm_georeferenced_model.laz`, `odm_orthophoto/odm_orthophoto.tif`, `odm_dem/dsm.tif`, `dtm.tif`), todėl atidarymas, LKS-94 perskaičiavimas, atsisiuntimas ir portalas veikia kaip anksčiau. Failai imami tiesiai iš serverio (`/engine/files/<užduotis>/…`, tik administratoriui).
   - Variklis kalba NodeODM API (`/engine/…`): įkėlimas dalimis, eiga, žurnalas, atšaukimas, `all.zip`. Vienas GPU – viena darbų eilė (3D modeliai ir realistiškas vaizdas). Paslaugą perkrovus nebaigtas projektas tęsiamas nuo paskutinio atlikto etapo; nepavykus – **Kartoti** (tęsti nuo nutrūkusios vietos arba viską iš naujo), baigus – **Perdaryti** (kitu režimu).
   - **Realistiškas vaizdas (Gaussian Splatting)** – *Aukštos kokybės* projektuose apmokomas automatiškai iš tų pačių kamerų ir taškų ([gsplat](https://github.com/nerfstudio-project/gsplat), Apache 2.0; ~30–90 min., 30 000 žingsnių, iki 3 mln. splatų, SH 3): stiklas, atspindžiai, medžiai atrodo kaip nuotraukose. Eiga matoma projektų sąraše. Atidarius 3D modelį realistiškas vaizdas **prijungiamas automatiškai**; 3D modelis lieka po juo nematomas – **visi matavimai vyksta ant tikslaus modelio**. Perjungti: klavišas **G**, mygtukas peržiūroje arba skydelis *Modelis* → *Realistiškas vaizdas*. Įkeliant atidarytą modelį klientui (portale *Įkelti dabar atidarytą modelį*) kartu įkeliamas ir realistiškas vaizdas (`scene.spz`) – klientas, atidaręs modelį, mato jį taip pat. Peržiūra – [Spark](https://sparkjs.dev) (MIT); `scene.ply` – standartinis 3DGS kitoms programoms. Originalus Inria 3DGS kodas nenaudojamas.
   - Seni ODM 3D projektai lieka sąraše (*Standartinis (ODM)* ir pan.) ir atsidaro kaip anksčiau; naujus 3D modelius kuria tik Atea variklis.
   - Rodomas **apytikslis RAM poreikis** (pagal nuotraukų skaičių, raišką ir kokybę) ir kiek RAM skirta serveriui. Jei gali neužtekti – įspėjama ir prieš pradedant paklausiama; pritrūkus programa vis tiek pasiūlys pakartoti su mažesne kokybe.
   - *Elipsoidiniai* (RTK numatytasis) → normaliniai LAS07: `H = h − N`, kur N – kvazigeoido aukštis (vienas skaičius objektui arba LIT15G tinklelio failas `.gtx` / Gravsoft `.gri` / `platuma ilguma N`).
   - Galima palikti elipsoidinius ir pataisyti kontroliniais taškais.
3. **Apdorojimas** – nuotraukos įkeliamos dalimis (su pakartojimais), kartu siunčiamas `geo.txt` su perskaičiuotais aukščiais ir RTK tikslumais (FIX nuotraukos gauna didesnį svorį).
   Eiga matoma projektų sąraše, naršyklę galima uždaryti. Serveris vienu metu apdoroja vieną užduotį (`NODEODM_PARALLEL`), todėl prie laukiančios užduoties parodoma, ko ji laukia. Užduotys, kurių nėra šios naršyklės sąraše, rodomos skiltyje *Kitos užduotys serveryje* (ir baigtos) – jas galima pridėti į sąrašą, atšaukti arba pašalinti. Pvz. pradėtos kitame kompiuteryje arba atidarius programą kitu adresu ar prievadu: projektų sąrašas saugomas naršyklėje atskirai kiekvienam adresui. Jei serveris nieko neapdoroja, o užduotis nepradedama, NodeODM užstrigo: `docker compose restart nodeodm` (užduotys neprarandamos). Baigus – **„3D modelis“** arba **„Taškai“** atsidaro iškart.

### Koordinatės

OpenDroneMap rezultatus visada pateikia WGS84 / UTM (Lietuvoje – 34N arba 35N). Programa juos **automatiškai perskaičiuoja į LKS-94 (EPSG:3346)**:
tekstūruotą modelį (`odm_textured_model_geo.obj` + `coords.txt` poslinkis) ir taškų debesį (`.laz`).
Transformacija – skersinė Merkatoriaus projekcija su 6 eilės Krüger eilute; patikrinta su PROJ (pyproj) – skirtumas < 0,001 mm.
LKS-94 koordinatės rodomos geodeziniu žymėjimu (X – šiaurė, Y – rytai), galima perjungti nustatymuose.

Prielaidos ir tikslumas:
- RTK pataisos turi būti ETRS89 sistemoje (pvz. **LitPOS** NTRIP). Kitų tinklų (ITRF) koordinatės gali skirtis ~0,7 m – tai matysite kontroliniuose taškuose.
- DJI `AbsoluteAltitude` su RTK paprastai yra elipsoidinis aukštis, bet tai priklauso nuo DJI Pilot 2 nustatymų ir XMP versijos – patikrinkite bent vienu kontroliniu tašku.
- Ortofoto ir DSM/DTM GeoTIFF failai archyve `all.zip` kol kas lieka UTM sistemoje (perprojektuoti galima QGIS / `gdalwarp -t_srs EPSG:3346`).

### Serverio diegimas

#### Windows (Docker Desktop)

1. Įdiekite [Docker Desktop](https://www.docker.com/products/docker-desktop/) ir jį paleiskite.
2. Atsisiųskite visą projektą (GitHub → **Code → Download ZIP**) ir išskleiskite.
3. Atidarykite aplanką `deploy` ir dukart spustelėkite **`start-windows.bat`**.
   Jis sukurs `.env` su slaptu raktu, paleis serverį ir atidarys `http://localhost:8080`.
   Programa visada paleidžiama tuo pačiu adresu **http://localhost:8080**: jei ji jau veikia, naudojamas jos prievadas; po sustabdymo palaukiama, kol Docker atlaisvins 8080. Kitas prievadas (8081…) parenkamas tik tada, kai 8080 tikrai užimtas kitos programos – tada parodoma, kuri programa jį užima. Pastovus adresas svarbus: naršyklė projektų sąrašą ir nustatymus saugo atskirai kiekvienam adresui. Paleidęs failas patikrina, ar programa atsidaro; jei ne – parodo konteinerių būseną ir `web` pranešimus.
4. Programoje **„Iš nuotraukų“** palikite adresą `./odm/`, o rakto laukelį – tuščią: per `http://localhost:8080` raktą prideda serveris.

**Atnaujinimas vienu paspaudimu – `deploy\update.bat`:** parodo, kas naujo, patikrina, ar serveris neapdoroja 3D projekto ar nemoko AI (jei taip – siūlo palaukti), parsiunčia naują versiją (`git pull`) ir paleidžia `start-windows.bat` (prieš perkuriant serverį – atsarginė duomenų kopija). Paskyros, užsakymai, failai ir ODM projektai išlieka. Dabartinė versija (data ir žymė) matoma programoje: **?** (Pagalba) apačioje ir vartotojo meniu.

OpenDroneMap versija užfiksuota (`ODM_VERSION`, dabar 3.6.2) – Atea pakeitimai (`deploy/odm/patch.py`) automatiškai patikrinami su ja kiekvienam pakeitimui (GitHub Actions), todėl atnaujinimas netikėtai ODM nepakeičia.

Kai naudojate vieno failo versiją (`release/…html`), programa pati suranda vietinį serverį prievaduose 8080–8099 (pvz. `http://localhost:8081/odm/` ir `/ai/`). Jei jungiatės tiesiai prie NodeODM (ne per 8080), įveskite `NODEODM_TOKEN` reikšmę iš `deploy/.env`.
Docker Desktop pagal nutylėjimą WSL2 skiria tik dalį RAM. Dideliems projektams sukurkite `%UserProfile%\.wslconfig`:

```ini
[wsl2]
memory=48GB
processors=12
```

**Jei kas nors neveikia** (komandos – aplanke `deploy`):

```bat
docker compose ps              :: visų dalių būsena (turi būti „running“)
docker compose logs --tail 50 ai
docker compose logs --tail 50 web
docker compose restart ai
```

`start-windows.bat` pabaigoje pats patikrina AI paslaugą ir, jei ji neatsako, parodo jos pranešimus.

#### Linux serveris

Reikia Linux serverio su Docker. Rekomendacijos: 1000 nuotraukų (48 MP) – 16+ branduolių, **64–128 GB RAM**, 500 GB+ SSD; **3D režimams (Atea variklis) reikia NVIDIA GPU** (rekomenduojama ≥ 12 GB VRAM). Windows: `start-windows.bat` NVIDIA plokštę aptinka pats ir paleidžia GPU versijas (`docker-compose.gpu.yml`: Atea variklis `engine`, `nodeodm:gpu`, AI su CUDA); jei nepavyksta – paleidžia be GPU (tada veikia tik *Tik ortofoto*); išjungti – `.env` `USE_GPU=0`. Pirmą kartą atsisiunčiama ~4 GB (PyTorch, COLMAP su CUDA).

```bash
cd deploy
cp .env.example .env        # įrašykite NODEODM_TOKEN
docker compose up -d --build
# su GPU:
docker compose -f docker-compose.yml -f docker-compose.gpu.yml up -d --build
```

Programa bus `http://serveris:8080`, NodeODM – per `/odm/` (programoje numatytas adresas), Atea variklis – per `/engine/` (randamas automatiškai tame pačiame serveryje). Rezultatai serveryje laikomi 30 dienų (`NODEODM_KEEP_MINUTES`).
Vieno failo versijai (`release/…html`) nurodykite pilną adresą, pvz. `http://serveris:8080/odm/`.

## Kelių valymo patikra (sniegas)

Pradžios ekranas → **Kelių valymo patikra** (tik administratoriui). Pasirinkite drono nuotraukas (JPG su GPS, kamera statmenai žemyn, rekomenduojama 30–60 m):

* **Kur kelias ir šaligatviai** – atpažįstama pačioje nuotraukoje AI modeliu **SAM 3** (Meta, „SAM License“ – leidžia komercinį naudojimą) pagal aprašymus „road“, „snow-covered road“, „sidewalk“, „snow-covered sidewalk“. Aprašymai konkuruoja su „snow-covered grass“, „snowbank“, „parking lot“: jei tą pačią vietą jie aprašo geriau (didesnis modelio balas), ji nelaikoma nei keliu, nei šaligatviu – iš viršaus apsnigta veja ir apsnigtas šaligatvis atrodo vienodai, todėl abejotinos vietos geriau praleidžiamos. Keliai nebūtinai turi būti žemėlapiuose. Šaligatviu laikomos tik siauros (≤ 5,5 m) juostos iki 10 m nuo kelio – plačios apsnigtos vejos ir aikštės atmetamos. Pirmą kartą serveris atsisiunčia modelį (~3,4 GB į `/models`, tikrinama sha256), analizė prasideda automatiškai. Veikia AI konteinerio GPU (~1–2 s nuotraukai; be GPU ~30 s).
* **Taisymas ir mokymasis** – nuotraukos lange (administratoriui) skiltis **Taisyti atpažinimą**: teptuku pažymite kelią (žalia), šaligatvį (rožinė) ir tai, kas nėra nei kelias, nei šaligatvis (oranžinė – veja, pylimas, aikštelė); užtenka kelių štrichų. **Išsaugoti ir perskaičiuoti** – serveryje iš SAM 3 vaizdo požymių pažymėtose vietose per ~1 s apmokoma maža galvutė, ir nuotrauka perskaičiuojama visa (ne tik pažymėtos vietos). Išmokta taikoma ir kitoms nuotraukoms (**Perskaičiuoti visas**); kuo daugiau pataisytų nuotraukų, tuo tiksliau. Kol niekas nepažymėta – naudojamas tik SAM 3 pagal aprašymus. Pažymėjimai saugomi serverio `/models/snow_learn` (tik administratoriui), štrichus galima vėl atidaryti ir taisyti; **Pamiršti viską, kas išmokta** – grįžta prie bendro modelio.
* **Teritorijos žemėlapis (patikimiausia nuolat prižiūrimoms teritorijoms)** – vieną kartą nubraižote gatves ir šaligatvius, kuriuos reikia tikrinti (**Teritorijos žemėlapis → Nubraižyti naują**): gatvė ar šaligatvis – ašies linija su pločiu metrais (numatyta 7 m ir 2 m) arba plotas. Fonas – palydovinė nuotrauka, savo ortofoto (.tif failas ar portalo ortofoto įrašas; tiksliausia – vasaros skrydžio ortofoto iš ODM) arba pačios drono nuotraukos. Galima importuoti GeoJSON (WGS84, `LineString` / `Polygon`, savybės `cls` = `road` | `sidewalk`, `width`, `name`). **Automatinis juodraštis** – priartinkite vietą ir spauskite **Atpažinti matomą sritį**: serveris (SAM 3, kaip ir patikroje, plytelėmis, fone su eiga) pažymi matomos srities gatves ir šaligatvius plotais (žiedo sala ir pan. lieka tuščia), jau nubraižytose vietose naujų nesiūlo. Vaizdas – įkelto ortofoto dalis (sumažinta iki ~10 cm/px; naudojama ir išmokta galvutė) arba, jei ortofoto nėra, palydovinė nuotrauka (~17 cm/px, sritis iki ~1 km). Juodraštį būtina peržiūrėti: klaidingus ruožus ištrinkite, kraštus patempkite; **Atšaukti juodraštį** pašalina paskutinį. Iš palydovinės nuotraukos šaligatviai atpažįstami prasčiau (siauri, po medžiais) – tiksliausia iš savo ortofoto. Pasirinkus teritoriją ir paspaudus **Perskaičiuoti visas**, kelio ir šaligatvio vieta imama iš žemėlapio – AI tik vertina sniegą juose. GPS paklaida kiekvienoje nuotraukoje taisoma automatiškai: žemėlapio keliai sutapdinami su keliu, matomu nuotraukoje (poslinkis iki ±4 m, posūkis iki ±2°; priimama tik kai sutapimas aiškiai pagerėja). Rezultatas – kiekvienam ruožui (sujungus visas jį mačiusias nuotraukas): nuvalyta / iš dalies / nenuvalyta / nenufotografuota, žemėlapyje ir ruožų CSV ar GeoJSON. Teritorijos saugomos portale (įrašo tipas „Teritorijos žemėlapis“) – mato ir keičia tik administratorius.
* **Sniegas** – šviesūs, mažai spalvoti plotai, platesni nei 0,6 m (ryškumas normalizuojamas – tinka ir rūke); automobiliai (RF-DETR) neįskaičiuojami. **Ženklinimas** – siauros pailgos baltos linijos važiuojamojoje dalyje.
* Nuotrauka pažymima **žaliai** (nuvalyta), **oranžiškai** (iš dalies) arba **raudonai** (nenuvalyta); sąraše – koordinatės (WGS84 ir LKS-94), gatvės pavadinimas, nuvalymo procentai; žemėlapyje – nuotraukų kontūrai tomis spalvomis. Paspaudus nuotrauką – langeliai, sniegas (raudona) ir ženklinimas (mėlyna) ant vaizdo.
* Gatvių pavadinimai – iš OpenStreetMap duomenų **šiame serveryje** (pirmą kartą automatiškai atsisiunčiama Lietuvos OSM byla ~250 MB iš Geofabrik ir sukuriamas indeksas, 5–15 min.); koordinatės niekur nesiunčiamos.
* Eksportas – CSV ir GeoJSON. **Įkelti klientui** – patikra (duomenys ir sumažintos nuotraukos) įkeliama į portalą; klientas ją mato skiltyje **Mano kelių patikros** (tik jam priskirtas).

Automobiliai išimami tik realaus dydžio (iki ~20 m) – klaidingos didelės detektoriaus dėžutės nebeišpjauna kelio. Apsnigti šaligatviai, kurių modelis neatskiria nuo vejos, gali likti neįvertinti. Modelis atsisiunčiamas iš patikrinto veidrodžio (`jetjodh/sam3`, failai identiški oficialiems); oficialų `facebook/sam3` galima naudoti su HuggingFace raktu: `ATEA_SAM3_REPO=facebook/sam3`, `HF_TOKEN=…` (AI konteinerio aplinkoje). Sniego ribos (`deploy/ai/snow.py`) pritaikomos pagal jūsų nuotraukas.

## Skrydžio planas

Viršutinėje juostoje paspauskite **„Planas“**.

**Teritorija.** Ją galima:
- pažymėti žemėlapyje (taškus galima tempti, kraštinės viduryje pridėti naują tašką, dešiniuoju pelės mygtuku pašalinti);
- įkelti iš KML ar GeoJSON;
- surasti pagal adresą ar koordinates.

**Misija.**
- *Tinklelis* – lygiagrečios linijos, kamera statmenai žemyn (galima kryžminis). Ortofoto, tūriams, reljefui.
- *5 krypčių* – tinklelis ir 4 įstriži praskridimai: kamera pakreipta (numatyta 45° nuo horizonto) ir nukreipta į š., r., p., v. Dronas skrenda statmenai žiūrėjimo krypčiai, atitrauktas nuo srities per `aukštis / tan(kampas)` (kad kadro centras būtų virš srities), jo kryptis fiksuota visą praskridimą. Pastatų sienoms, fasadams, stiklui – geriausiam 3D modeliui ir realistiškam vaizdui (~5× daugiau nuotraukų).
- *Orbita* – pažymėkite pastato kontūrą ir nurodykite aukštį: 1–3 ratai aplink pastatą (aukščiausias – virš stogo, žemiausias – ~pusė pastato aukščio), kamera kiekviename taške nukreipta į pastato vidurį, nuotraukų rate – pagal išilginį persidengimą artimiausioje sienoje (dronas sustoja kiekviename taške). Spindulys – automatiškai (≥ 15 m nuo sienos) arba nurodomas. Papildo statmeną tinklelį.
- DJI KMZ kiekviename taške turi aukštį, greitį, drono kryptį ir kameros kampą (DJI Pilot 2: Mavic 3E / 3T, M30, M4E). Failų pavadinimai – be lietuviškų raidžių (kitaip naršyklė ar pultas gali juos pakeisti).

**Kamera.** Pasirinkite iš sąrašo (Anzu Raptor T / Mavic 3T, Mavic 3E, Matrice 4E, Phantom 4 RTK, M30T) arba nuskaitykite iš vienos savo drono nuotraukos (EXIF).

**Tikslumas.** Įveskite norimą GSD (cm/px) – aukštis apskaičiuojamas (arba atvirkščiai). Pvz. Mavic 3E 100 m aukštyje: 2,73 cm/px. Virš 120 m programa įspėja.

**Maršrutas.** „Gyvatėlė“ apskaičiuojama pagal išilginį ir skersinį persidengimą.
- Kryptis parenkama taip, kad linijų būtų mažiausiai, arba nurodoma ranka.
- Kryžminis (dvigubas) skrydis – geresniam 3D modeliui.
- Greitis ribojamas pagal kameros kadro intervalą.

**Skaičiai:** plotas, linijos, nuotraukos, maršruto ilgis, greitis, trukmė (su skrydžiu iki teritorijos, jei pažymėta pakilimo vieta) ir akumuliatorių skaičius.

**Eksportas:**
- **KML** (sritis + maršrutas) – sritį importuokite į pulto programą kaip kartografavimo misiją ir nustatykite parodytus parametrus;
- **DJI WPML (KMZ)** – maršruto taškai su fotografavimu kas N m (DJI Pilot 2 formatas; su Anzu Smart Control dar nebandyta);
- **GeoJSON**.

Planai išsaugomi naršyklėje.

## Tiesioginė transliacija

Viršutinėje juostoje spauskite **„Transliacija“** ir įklijuokite nuorodą. Vienu metu galima žiūrėti kelias transliacijas (1, 2×2, 3×3 tinklelis). Prie kiekvienos yra mygtukai:
- kadras PNG;
- įrašas (MP4 arba WebM);
- garsas;
- visas ekranas;
- prisijungimas iš naujo.

Nutrūkus ryšiui programa jungiasi iš naujo pati. Jei ryšys nutrūksta įrašant, jau įrašyta dalis išsaugoma. Transliacijos toliau rodomos ir įrašomos, kai grįžtate į 3D vaizdą. Nuorodos įsimenamos šioje naršyklėje.

| Nuoroda | Kaip rodoma | Vėlavimas |
|---|---|---|
| `rtsp://`, `rtmp://`, `srt://` (dronai, IP kameros) | per serverio MediaMTX → WebRTC, jei nepavyksta – HLS | ~0,2–0,5 s (WebRTC) |
| `…m3u8` (HLS) | tiesiogiai; jei šaltinis neleidžia (CORS) – per serverį | 1–3 s |
| `…/whep` (WebRTC), MediaMTX `:8889/kelias` | tiesiogiai | ~0,2 s |
| MP4 / WebM, MJPEG, `snapshot.jpg` | tiesiogiai (kadras atnaujinamas kas sekundę) | — |
| YouTube, Twitch, Vimeo | įterptas grotuvas (be kadrų ir įrašymo) | — |

**Drono transliacija į kompiuterį.** Valdymo pulte (DJI Pilot 2, Anzu Smart Control ir kt.):
1. Pasirinkite **Transliacija → RTMP**.
2. Įveskite adresą `rtmp://<kompiuterio-IP>:1935/drone`. IP sužinosite komanda `ipconfig` → *IPv4 Address*.
3. Transliacija atsiras skiltyje „Gaunamos transliacijos“. Spustelėkite ją, kad pradėtumėte žiūrėti.

Taip pat priimama RTSP (`rtsp://IP:8554/drone`) ir SRT (`srt://IP:8890?streamid=publish:drone`).

Reikalavimai:
- pultas ir kompiuteris turi būti tame pačiame tinkle;
- Windows užkarda turi leisti Docker Desktop.

Paslauga veikia `deploy/` serveryje (konteineris `mediamtx`, nustatymai `deploy/mediamtx.yml`). Naudojami prievadai:
- 1935 – RTMP;
- 8554 – RTSP;
- 8890/udp – SRT;
- 8189 – WebRTC.

RTMP ir RTSP prievadus galima pakeisti `.env` faile (`LIVE_RTMP_PORT`, `LIVE_RTSP_PORT`). Žiūrint per WebRTC iš kito kompiuterio, į `LIVE_HOSTS` įrašykite serverio IP, pvz. `LIVE_HOSTS=127.0.0.1,192.168.1.10`. Be šio nustatymo vaizdas bus rodomas per HLS.

Drono vaizdas paprastai būna H.264 – jį rodo Chrome, Edge, Firefox ir Safari. H.265 (HEVC) rodomas tik naršyklėse, kurios jį palaiko (Chrome / Edge su aparatiniu dekodavimu, Safari).

**Dronai (diab): būsena ir žemėlapis.** Kortelė „Dronai (diab)“ transliacijos puslapyje jungiasi prie diab (`wss://atea.diab.app/api/ws/v2/dashboard`) taip pat, kaip diab tinklalapis.
- **Raktas:** diab tinklalapyje F12 → Network → WS → `dashboard` → Headers → `Sec-WebSocket-Protocol` (visa reikšmė). Saugomas tik naršyklėje; jei tai JWT, rodoma, iki kada galioja.
- **Ryšys:** „Automatiškai“ – pirma tiesiogiai, nepavykus – per mūsų serverį (`/ext/diab/…`, nginx; leidžiami tik `*.diab.app` adresai).
- **Rodoma:** visi dokai ir dronai – būsena, baterija, RC, vėjas, lietus, temperatūra; įspėjimai (stiprus vėjas ≥ 10 m/s, lietus, baterija < 25 %).
- **Žemėlapis:** dokai, skrendantis dronas (kryptis, aukštis, baterija), nuskristas maršrutas, drono sekimas; maršrutas atsisiunčiamas GPX.
- **Susiejimas su transliacija:** jei transliacijos pavadinime yra doko kodas ar pavadinimas (pvz. „ATEA1“), langelyje rodomi to drono duomenys. AI įraše:
  - drono vieta rodoma vaizde ir įvykių kadruose;
  - `skaiciai.csv` ir `ivykiai.csv` papildomi koordinatėmis;
  - ataskaitoje – nuoroda į vietą žemėlapyje;
  - ZIP'e – `marsrutas.gpx`.
- **Gauti duomenys:** skiltis rodo paskutinį diab pranešimą (be piloto duomenų) – skrydžio metu galima pamatyti visus laukus. Aukštis, kryptis ir greitis rodomi, jei diab juos siunčia.

**AI aptikimas transliacijoje.** Mygtukas ✨ prie transliacijos įjungia žmonių ir transporto aptikimą.
- Kadrai siunčiami į vietinę AI paslaugą (RF-DETR, be interneto); ant vaizdo piešiami rėmeliai, rodomi skaičiai.
- Detalumas:
  - **Greitas** – visas kadras vienu kartu, ~1–3 s;
  - **Įprastas** – kadras skaidomas į 6 dalis;
  - **Detalus** – pilna raiška plytelėmis, mažiems objektams iš didelio aukščio.
- Galima įjungti įspėjimą (garsas ir pranešimas), kai aptinkamas žmogus.
- **Objektų sekimas** („Sekti objektus“, įjungta pagal nutylėjimą):
  - kiekvienas objektas gauna numerį (#1, #2…);
  - kai objektas dingsta iš kadro ir vėl pasirodo, jis atpažįstamas pagal išvaizdą (viršutinės ir apatinės dalies spalvas), todėl skaičiuojamas ne kaip naujas;
  - kiek laiko prisimenamas dingęs objektas, galima pasirinkti (1 min. – visas įrašas);
  - rodoma, kiek objektų matosi dabar ir kiek skirtingų matyta iš viso; įspėjama tik apie naujus objektus;
  - atpažinimas apytikslis: vienodai apsirengę žmonės (vienodos liemenės ir šalmai) gali būti supainioti.
- **Šalmo būsenos fiksavimas** (savo modeliui su šalmų klasėmis, kai objektai sekami):
  - „Žmogus“, „Su šalmu“ ir „Be šalmo“ sekami kaip vienas žmogus, persidengiantys jo rėmeliai sujungiami;
  - kol neaišku, rodoma „Žmogus“; būsena užfiksuojama, kai AI 2 kartus tikras ≥ pasirinktos ribos (60–90 %) arba 1 kartą ≥ riba + 15 %;
  - pavieniai „persigalvojimai“ būsenos nekeičia; ji pakeičiama, kai kita būsena kelis kartus matoma užtikrintai (pvz. žmogus nusiėmė šalmą);
  - įspėjimas ir ataskaita – tik užfiksuotos būsenos.
- AI veikia CPU, todėl transliacijai greičiausias modelis yra `AI_DETECTOR=nano` faile `.env` (tada perkurkite AI: `start-windows.bat`).
- **Dideli failai** (įrašai, ortofoto, modeliai) keliami dalimis po 32 MB – per Cloudflare vienos užklausos riba yra 100 MB; nutrūkus ryšiui tęsiama nuo paskutinės gautos dalies. Jei įkelti nepavyksta, tuščia kortelė nepaliekama, o įrašas atsisiunčiamas į kompiuterį. Dirbant pačiame serverio kompiuteryje greičiau atidaryti `http://localhost:8080` – tada failai neina per internetą.
- **Kur išsaugoma (prisijungus administratoriui):** vaizdo įrašas – skiltyje **Įrašai** (jei įjungtas AI – su rėmeliais, skaičiais, data ir laiku, kaip ataskaitoje), AI ataskaita (ZIP su tuo pačiu vaizdu, įvykiais, CSV) – **Ataskaitos**. WebM įrašams įrašoma trukmė; serveris po įkėlimo kiekvieną vaizdo įrašą perpakuoja `ffmpeg` (be perkodavimo): įprastas MP4 su rodykle pradžioje / WebM su trukme, be tuščių takelių – kad grotų ir prasisuktų visose naršyklėse ir grotuvuose (anksčiau įkelti sutvarkomi paleidus serverį). Jei naršyklė įrašo vis tiek parodyti negali, peržiūroje parodoma priežastis. Abu iš pradžių matomi tik administratoriui; klientams priskiriami ar ištrinami tose skiltyse. Ataskaita kuriama, kai įrašymo pradžioje įjungtas AI. Be serverio (ar klientui) – atsisiunčiama į kompiuterį, kaip anksčiau.
- **Įrašas su AI ir ataskaita klientui:** jei AI įjungtas, įrašymas (⏺) įrašo vaizdą su rėmeliais, skaičiais, data ir laiku. Sustabdžius atsisiunčiamas ZIP:
  - `ataskaita.html` – atsidaro bet kurioje naršyklėje: vaizdo įrašas, santrauka (kai sekama – kiek skirtingų objektų, daugiausia vienu metu, vidutiniškai, kiek laiko matėsi); sekant objektus įvykių sąraše – vienas įrašas kiekvienam objektui (#numeris, visi laikotarpiai, kai matėsi, ir geriausias jo kadras), laiko juosta (kiekvienai grupei – linija per visą įrašą ir jos spalvos taškai, kai objektų buvo užfiksuota; didesnis taškas – daugiau vienu metu; spustelėjus – peršokama į vaizdą), įvykių sąrašas – vienas įrašas kiekvienam objektų pasirodymui (AI kortelėje „Į įrašo ataskaitos įvykius“ galima pasirinkti, kurios grupės patenka į įvykius, santrauką ir grafiką – pvz. tik „Be šalmo“; kadruose apvedamos tik jos) (nuo–iki, daugiausia) su geriausiu AI analizuotu kadru, kuriame rėmeliai tiksliai ant objektų; pavieniai praleisti kadrai įvykių nedubliuoja; spustelėjus laiką – peršokama į įrašo vietą; galima spausdinti į PDF;
  - `irasas.mp4 / .webm` – vaizdas su žymėjimais;
  - `skaiciai.csv`, `ivykiai.csv` (Excel), `duomenys.json`, `kadrai/`.
  - **Skrydis (jei transliacija iš DIAB doko ir gaunama telemetrija):** ataskaitoje – skrydžio maršrutas palydoviniame žemėlapyje (linijos spalva – aukštis, S / F – įrašo pradžia ir pabaiga, D – dokas, sunumeruoti įvykiai jų vietose – spustelėjus peršokama į vaizdą; žymeklis juda kartu su vaizdu), santrauka (nuskrista, aukštis, greitis, baterija ir kiek sunaudota, toliausiai nuo doko, vėjas, silpniausias valdymo signalas) ir aukščio / greičio / baterijos grafikai laike; ZIP'e – `telemetrija.csv` (kas sekundę), `marsrutas.gpx` (Google Earth, QGIS), `skrydis/zemelapis.jpg`. Maršruto GPX įkeliamas ir prie įrašo portale. Jei telemetrijos nėra – šių skilčių ataskaitoje nėra.
  - **Įrašas be AI, bet su telemetrija** – sukuriama **Skrydžio ataskaita** (vaizdas, maršrutas, santrauka, grafikai, CSV, GPX), administratoriui – skiltyje **Ataskaitos**.
  - Telemetrija imama iš kortelės **Dronų telemetrija (diab)** – ji turi būti prijungta įrašo metu. Dokas susiejamas su transliacija pagal pavadinimą (transliacijos pavadinime – doko pavadinimas ar kodas); jei taip nesusieja – naudojamas vienintelis dokas arba vienintelis tuo metu skrendantis dronas.
  
  Kadras (📷) su įjungtu AI taip pat išsaugomas su rėmeliais ir laiku.
- **Drono telemetrija:** kortelėje „Dronai (diab)“ kiekvienas dokas rodomas su drono piktograma (pasukta pagal kryptį; priekis – oranžinis), baterijos juosta, aukščiu, greičiu (ir kilimu / leidimusi), kryptimi, signalu ir doko oro sąlygomis; skrendantis dronas paryškinamas. Žemėlapyje dronas – minimalistinis kvadrokopteris, pasuktas pagal skrydžio kryptį, dokas – nusileidimo aikštelė „H“. Ant transliacijos vaizdo – ženkliukai: dronas ir būsena, baterija, aukštis, greitis, signalas.
- **Kaupti kadrus modelio mokymui:** kas kelias sekundes išsaugomas kadras su automatiniais rėmeliais. „Atsisiųsti (ZIP)“ pateikia YOLO formato rinkinį (images/, labels/, data.yaml), jau su klasėmis `helmet` ir `no_helmet`. Rinkinį galima papildyti žymėjimo programoje (CVAT, Label Studio, Roboflow) ir naudoti modelio pritaikymui, pvz. šalmų atpažinimui.

**Savas AI modelis (pvz. šalmai).** Kortelė „Savas AI modelis“ transliacijos puslapyje:
1. Pažymėkite kadrus Label Studio (`docker run -d --name label-studio --restart unless-stopped -p 8085:8080 -v label-studio-data:/label-studio/data heartexlabs/label-studio:latest`, adresas http://localhost:8085) ir eksportuokite **YOLO** formatu (ZIP).
2. **Mokyti naują modelį…** → pasirinkite ZIP, pavadinimą, dydį ir epochų skaičių.
   - Programa parodo kadrų skaičių, klases ir apytikslę trukmę.
   - Mokoma AI konteineryje (`deploy/ai/train.py`, RF-DETR fine-tuning nuo COCO svorių). Rinkinys dalijamas 85 / 15 (mokymas / patikra).
   - Kortelėje rodoma eiga: epocha, likęs laikas, tikslumas (mAP50). Mokymą galima nutraukti.
3. Baigus – **Naudoti**. AI aptikime atsiranda modelio klasės (pvz. `helmet`, `no_helmet`), įspėjimą galima nustatyti pasirinktai klasei (pvz. „be šalmo“).
4. Papildžius rinkinį, eksportuokite visą Label Studio projektą iš naujo ir apmokykite naują modelį. Senus modelius galima ištrinti.

Modeliai saugomi Docker tome `ai-models`, todėl išlieka atnaujinus programą. Procesoriumi mokymas trunka valandas, todėl mokykite, pavyzdžiui, per naktį: „Mažas“ modelis yra ~3 kartus greitesnis už „Didelį“. Su NVIDIA GPU (`docker-compose.gpu.yml`) mokymas yra keliasdešimt kartų greitesnis.

### Transliacijos klientams iš interneto per persiuntėją (VPS)

Per Cloudflare Tunnel klientas transliaciją gauna per **HLS** (~2–4 s vėlavimas): WebRTC vaizdas (UDP) tuneliu nepereina, o
kompiuteris už mobiliojo ryšio (CGNAT) iš interneto nepasiekiamas. Persiuntėjas – nedidelis VPS su viešu IP (pvz. Hetzner
Cloud CPX02, Helsinkis, Ubuntu 24.04):

```
Dronas → šis kompiuteris (MediaMTX) ──1 srautas, RTSPS, šifruota──► VPS (MediaMTX) ──WebRTC, ~0,3–0,5 s──► klientai
                     ffmpeg (portalas), tik kol kas nors žiūri                      ryšio nustatymas – per šį serverį
```

- **Įdiegimas:** `deploy\relay-setup.bat` → VPS IP → root slaptažodis (iš Hetzner laiško). Skriptas sugeneruoja raktą, įrašo
  `RELAY_HOST`, `RELAY_KEY`, `RELAY_AUTH` į `deploy\.env` ir per SSH įdiegia MediaMTX (v1.21.2, systemd, ugniasienė: 22, 8322,
  8889, 8189, 1935, 8890/udp). Tada – `start-windows.bat`. Pakartotinai paleidus – atnaujina (tas pats raktas).
- **Kaip veikia:** klientui iš interneto atidarius transliaciją, portalas paleidžia `ffmpeg`, kuris tą patį srautą (be
  perkodavimo) siunčia į VPS. Programa kas 25 s praneša, kad dar žiūrima; po 60 s be žiūrovų siuntimas sustabdomas. Iš
  kompiuterio išeina **vienas** srautas, kad ir kiek žiūrovų – svarbu mobiliajam internetui.
- **Saugumas:** WebRTC ryšio nustatymas eina per šį serverį (`/live/relay/`, nginx tikrina, ar klientui transliacija
  priskirta) – VPS raktą prideda nginx, klientas jo nemato; vaizdas klientui eina tiesiai iš VPS (UDP 8189). VPS priima
  tik su raktu ir tik šifruotai (RTSPS / HTTPS); valdymo API ir HLS išjungti.
- **Atsarginis kelias:** jei VPS nepasiekiamas – automatiškai HLS kaip anksčiau. Vietiniame tinkle – WebRTC tiesiai.
- **Išorinė transliacija (pvz. drono bazinė stotis ar partnerio sistema):** siuntėjas transliaciją siunčia į VPS, o šis
  kompiuteris ją pasiima šifruotu RTSPS ryšiu (tikrinama VPS sertifikato kontrolinė suma) – tik tol, kol kas nors žiūri.
  `relay-setup.bat` sugeneruoja atskirą raktą (`RELAY_INGEST_KEY`) ir parodo adresus siuntėjui:

  ```
  RTMP: rtmp://<VPS-IP>:1935/in_dbox?user=ingest&pass=<RELAY_INGEST_KEY>
  SRT:  srt://<VPS-IP>:8890?streamid=publish:in_dbox:ingest:<RELAY_INGEST_KEY>
  ```

  Jei siuntėjas prašo atskirai serverio ir rakto (stream key): serveris `rtmp://<VPS-IP>:1935/`, raktas
  `in_dbox?user=ingest&pass=<RELAY_INGEST_KEY>`. Programoje transliacija matoma skiltyje „Drono transliacija į šį
  kompiuterį“ pavadinimu `dbox` (`RELAY_INGEST` – keli pavadinimai kableliais, pvz. `dbox,dbox2`). Su šiuo raktu galima
  tik siųsti ir tik į kelius `in_…` – žiūrėti ar perimti kitų transliacijų juo negalima.

## Paskyros, klientai ir prieiga iš interneto

Kai programa paleista serveryje (`deploy/`, `start-windows.bat`), į ją reikia prisijungti. Vaidmenys:
- **Administratorius** – visos funkcijos: 3D modelių atidarymas, ODM, planavimas, transliacijos, AI mokymas, klientų valdymas.
- **Tema:** antraštėje šalia kalbos perjungiklio – tamsi arba šviesi; įsimenama naršyklėje.
- Kiekvienas langas atsidaro su „← Pradžia“ mygtuku. Retai naudojamos šoninių stulpelių kortelės (pvz. „Dronai (diab)“, „Savas AI modelis“, apdorojimo serveris) sutrauktos; paspaudus pavadinimą – išsiskleidžia, būsena įsimenama.
- Prisijungus atsidaro **pradžios ekranas** su dideliais mygtukais pagal teises. Logotipas arba „Pradžia“ antraštėje grąžina į jį, kaip ir puslapio „×“.
- **Klientas** – tik tai, ką jam priskyrėte. Mygtukai:
  - **Užsakyti darbą** – žr. „Užsakymai“ žemiau;
  - **Mano 3D modeliai** – peržiūra ir matavimai;
  - **Mano ortofoto žemėlapiai** – ortofoto peržiūra ir matavimai naršyklėje (atstumas, plotas, LKS-94 koordinatės), GeoTIFF atsisiuntimas;
  - **Mano gyvos transliacijos** – žiūrėjimas, AI aptikimo įjungimas ir atpažįstamų objektų pasirinkimas (kadrus ir įrašus pateikia administratorius);
  - **Mano ataskaitos**, **Mano įrašai** – peržiūra ir atsisiuntimas: **Atidaryti HTML ataskaitą** atidaro AI ataskaitą iš ZIP iškart naršyklėje (vaizdas, įvykiai, grafikas, spausdinimas į PDF; ataskaita rodoma izoliuotai, be jos skriptų), **Atsisiųsti ZIP** – visą archyvą; vaizdo įrašai peržiūrimi programos lange.

**Užsakymai** (pradžios ekrane: klientui – **Užsakyti darbą**, administratoriui – **Užsakymai**):
- **Klientas** per du žingsnius:
  1. **Teritorija** – randa vietą paieška (adresas ar koordinatės) arba „Mano vieta“, žemėlapyje spustelėja kampus (telefone – bakstelėja; dviem pirštais keičiamas mastelis), užbaigia „Baigti“. Plotas rodomas iškart, adresas užpildomas automatiškai. Galima įkelti KML / GeoJSON, taškus tempti, pridėti ar pašalinti.
  2. **Darbas** – pavadinimas, darbų tipai (ortofoto, 3D modelis, tūriai, topografija, apžiūra, progreso stebėjimas, terminė apžiūra, foto / video, transliacija, kita), aprašymas, pageidaujama data, telefonas.
- Užsakymo puslapyje matoma eiga (Naujas → Priimtas → Vykdomas → Atliktas), suplanuota data, kaina, administratoriaus pastaba, **rezultatai** (paspaudus atsidaro) ir **žinutės** (Enter – siųsti). Kol užsakymas naujas, klientas jį gali redaguoti; naują ar priimtą – atšaukti.
- **DBOX skrydžio zona:** užsakymų žemėlapyje rodoma DBOX vieta (aikštelė „H“) ir žalias apskritimas – kiek toli dronas gali nuskristi. Administratorius ją nustato sąrašo viršuje (**Keisti**): pavadinimas, koordinatės (arba spustelėjus žemėlapyje, arba paėmus iš diab telemetrijos) ir spindulys km; galima keli DBOX. Programa, prisijungus prie diab, įsimena toliausią matytą drono atstumą nuo doko ir jį pasiūlo kaip spindulį. Jei kliento pažymėta teritorija už zonos – jis įspėjamas (užsakyti vis tiek galima).
- **Administratorius** mato visus užsakymus sąraše (filtrai Aktyvūs / Nauji / Atlikti / Visi, paieška) ir žemėlapyje spalvomis pagal būseną – spustelėjus sritį atsidaro užsakymas. Keičia būseną, suplanuotą datą, kainą, pastabą klientui, prideda **rezultatus** (3D modelius, ataskaitas, įrašus, transliacijas – jie automatiškai priskiriami užsakymo klientui), rašo žinutes, gali užregistruoti užsakymą klientui (pvz. gautą telefonu) ar jį ištrinti.
- Naujienos (naujas užsakymas, būsenos pakeitimas, žinutė) pažymimos sąraše ir pradžios ekrano mygtuke; atidarytas langas atsinaujina kas 30 s.
- Klientas mato tik savo užsakymus; teritorijos koordinatės ir plotas tikrinami serveryje, žinučių ir užsakymų kiekis ribojamas. Adreso paieška – OpenStreetMap Nominatim (tik paspaudus „Ieškoti“).

**Kaip tai veikia:**
- Teises tikrina serveris, ne naršyklė. Portalas (`deploy/portal`, FastAPI + SQLite) saugo paskyras, priskyrimus ir failus Docker tome `portal-data`.
- nginx kiekvieną `/odm/`, `/ai/`, `/live/` ir `/ext/` užklausą tikrina per `auth_request`:
  - ODM, AI mokymas ir transliacijų serverio valdymas – tik administratoriui;
  - klientui – tik jam priskirtos transliacijos ir AI aptikimas.
- Kitų klientų duomenys neatskleidžiami – serveris atsako „nėra“.

**Saugumas:**
- slaptažodžiai užšifruojami scrypt (su druska); sesijos slapukas HttpOnly, SameSite=Strict, per HTTPS – Secure;
- keičiančioms užklausoms reikalinga `X-Atea` antraštė (apsauga nuo kitų svetainių užklausų);
- prisijungimo bandymai ribojami;
- **dviejų žingsnių prisijungimas** (rekomenduojama administratoriui): viršuje paspaudus savo vardą → **Dviejų žingsnių prisijungimas** → slaptažodis → QR kodą nuskenuokite telefono programėle (Google / Microsoft Authenticator) → įveskite kodą. Toliau prisijungiant reikia ir 6 skaitmenų kodo; tas pats kodas antrą kartą netinka. Pametus telefoną – serverio kompiuteryje `docker compose exec portal python app.py reset-mfa el@pastas.lt`;
- **veiksmų žurnalas** (administratoriui: vardas → **Veiksmų žurnalas**, paieška, CSV): prisijungimai ir nesėkmingi bandymai, paskyrų, duomenų, priskyrimų ir užsakymų keitimai, failų peržiūros ir atsisiuntimai – klientų ir administratoriaus (taip pat ODM / variklio rezultatų atsisiuntimai). Visas žurnalas: `docker compose exec portal python app.py audit 365 > zurnalas.csv`;
- kvietimo nuorodos vienkartinės ir galioja 7 dienas;
- išjungus paskyrą sesijos iškart nutraukiamos;
- transliacijos šaltinio adresas ir raktai lieka serveryje – klientas gauna tik kelią;
- transliacijų serveris (MediaMTX) leidžia žiūrėti tik programai (Docker tinklas `atea3d`, 172.29.88.0/24); dronai ir kameros siųsti gali iš vietinio tinklo, bet tiesiai per RTSP / RTMP žiūrėti negalima;
- prieigos tikrinimas atmeta adresus su `..`, `//` ar `%` užkoduotais simboliais (kad nebūtų galima apeiti patikros);
- HTML ir kiti aktyvūs failai tik atsisiunčiami, ne atidaromi naršyklėje.

**Pirmas paleidimas:**
1. `start-windows.bat` paleidžia serverį. Jei administratoriaus dar nėra, jis paprašo el. pašto (arba paleiskite `deploy\create-admin.bat`).
2. Atsiradusią nuorodą atidarykite naršyklėje ir nusistatykite slaptažodį. `create-admin.bat` tinka ir pamiršus slaptažodį.

**Klientai ir duomenys:**
- **Klientas:** „Mano sritis“ → **Klientai** → **Sukurti paskyrą**. Nuorodą nusiųskite klientui (mygtukas „Siųsti el. paštu“) – slaptažodį jis nusistatys pats.
- **3D modeliai, ortofoto, ataskaitos, įrašai:** atitinkamoje skiltyje **Įkelti naują** (galima ir „Įkelti dabar atidarytą modelį“), pažymėkite klientus. Ortofoto patogiausia įkelti iš ortofoto peržiūros – **Įkelti į portalą klientui**. Visus juos galima pridėti ir kaip užsakymo rezultatus.
- **Transliacijos:** transliacijos langelyje mygtukas 👤 **Priskirti klientams**.

**El. laiškai (nebūtina):** `deploy\.env` užpildžius `SMTP_*` (pvz. Microsoft 365: `SMTP_HOST=smtp.office365.com`, `SMTP_PORT=587`, `SMTP_USER` / `SMTP_FROM` – pašto dėžutė su įjungtu „Authenticated SMTP“, `SMTP_PASS` – jos slaptažodis) ir paleidus `start-windows.bat`:
- kvietimas klientui išsiunčiamas automatiškai (nuoroda vis tiek parodoma);
- prisijungimo lange veikia **Pamiršote slaptažodį?** – nuoroda naujam slaptažodžiui (galioja 7 dienas, prašymai ribojami, neatskleidžiama, ar paskyra yra);
- administratorius gauna laišką apie naują kliento užsakymą ir žinutes; klientas – apie būsenos, datos, kainos pakeitimus, naujus rezultatus, žinutes ir jam priskirtus 3D modelius, ataskaitas, įrašus, transliacijas. Laiško mygtukas atidaro tą užsakymą;
- kiekvienas vartotojas pranešimus gali išjungti: viršuje paspaudus savo vardą → **Pranešimai el. paštu**;
- patikrinti: `docker compose exec portal python app.py test-email jusu@adresas.lt`. Neišsiųsti laiškai kartojami 3 kartus, klaidos – `docker compose logs portal`.

**Serverio perkėlimas į kitą kompiuterį:**
1. **Senajame:** `deploy\perkelti-eksportas.bat` – nurodykite aplanką (geriausia išorinis USB diskas). Išsaugomi `.env` (raktai, Cloudflare tunelis, persiuntėjas), paskyros, užsakymai ir jų istorija, klientų failai, savi AI modeliai ir, jei pasirenkate, ODM projektai. Senasis serveris sustabdomas ir pats nebepasileidžia (kad Cloudflare tunelis neskirstytų užklausų dviem kompiuteriams).
2. **Naujajame:** įdiekite Docker Desktop ir Git, `git clone https://github.com/jokubaskas/3D-viewer.git C:\3D-viewer`, tada `deploy\perkelti-importas.bat` – atkuria viską ir paleidžia `start-windows.bat` (NVIDIA GPU naudojamas automatiškai).
3. Patikrinkite: `.env` `LIVE_HOSTS` (naujo kompiuterio IP), drono / pulto RTMP adresas (`rtmp://<naujas-IP>:1935/…`), `BACKUP_DIR` (ar toks diskas yra), `%UserProfile%\.wslconfig` (Docker RAM).
4. ODM projektų sąrašas laikomas naršyklėje: kitoje naršyklėje projektai matomi skiltyje „Kitos užduotys serveryje“ → **Pridėti visas į sąrašą**.

**Prieiga iš interneto (Cloudflare Tunnel)** – maršrutizatoriuje nieko atidaryti nereikia, HTTPS automatiškai:
1. Domenas (pvz. `atea3d.lt`, ~10 €/m.) turi būti valdomas Cloudflare (nemokamas planas): Cloudflare → **Add a domain** → pakeiskite domeno registratoriaus vardų serverius (nameservers) į Cloudflare nurodytus.
2. Cloudflare **Zero Trust** → **Networks** → **Tunnels** → **Create a tunnel** → **Cloudflared** → pavadinimas → nukopijuokite **raktą (token)**. Programos diegti nereikia – ji paleidžiama Docker'yje.
3. Tunelio **Public Hostname**: pvz. `3d.atea3d.lt`, **Service**: `HTTP`, `web:80`.
4. `deploy\.env` faile įrašykite `CF_TUNNEL_TOKEN=<raktas>` ir `PUBLIC_URL=https://3d.atea3d.lt`, paleiskite `start-windows.bat`.
5. Rekomenduojama: Cloudflare → **Security** → **WAF** → **Rate limiting rules** – riboti `/api/auth/` užklausas (pvz. 20 per minutę iš vieno IP).

**Pastabos:**
- Kompiuteris turi būti įjungtas ir neužmigęs: Windows → Maitinimas → Miegas: **Niekada**; Docker Desktop → **Start when you sign in**.
- **Duomenys atnaujinant neištrinami:** paskyros, užsakymai ir jų istorija, priskyrimai, DBOX zona ir klientų failai saugomi Docker tome `portal-data`, kuris išlieka atnaujinant (`update.bat` arba `git pull` + `start-windows.bat`), perkuriant konteinerius ir paleidus `docker compose down`. Jį ištrina tik `docker compose down -v`, `docker volume rm` / `prune` ar Docker Desktop **Clean / Purge data / Reset to factory defaults** – to nedarykite.
- **Atsarginės kopijos (automatiškai):** portalas kas parą ir `start-windows.bat` – prieš kiekvieną atnaujinimą – padaro kopiją į aplanką kompiuteryje (numatyta – `atea3d-atsargines-kopijos` šalia programos aplanko; kitą vietą nurodykite `deploy\.env` faile, pvz. `BACKUP_DIR=O:\` – disko šaknyje sukuriamas aplankas `Atea3D-atsargines-kopijos`). Vietiniame diske kopijos rašomos tiesiai ten; **tinklo ar USB diske** – daromos vietoje ir kas valandą (bei paleidžiant `start-windows.bat`) nukopijuojamos į jį (Windows užduotis „Atea3D atsargines kopijos“, `robocopy` be trynimo), nes Docker tinklo diskų nemato, o atjungus USB serveris turi veikti toliau. Nukopijuoto kelio nematomi simboliai (pvz. iš Windows ypatybių) pašalinami automatiškai. Ten:
  - `db/portal-<data>-<priežastis>.db` – visa duomenų bazė (laikomos 30 paskutinių);
  - `files/` – klientų failų kopija (kopijuojami tik nauji ir pasikeitę);
  - `deleted/` – ištrinti failai, laikomi dar 30 dienų.
  Kopija išlieka net ištrynus Docker duomenis ar visą programos aplanką.
- **Atkūrimas:** `deploy\restore-backup.bat` – parodo kopijas, pasirenkate (Enter – naujausia); prieš atkuriant dabartinė būsena įrašoma kaip kopija `pries-atkurima`, tad atkūrimą galima atšaukti. Jei `start-windows.bat` randa kopiją, bet paskyrų nėra – įspėja ir pasiūlo atkurti. Rankinė kopija: `docker compose exec portal python app.py backup`.
- Naršyklėje (ne serveryje) saugomi: ODM projektų sąrašas, matavimai, išsaugotos transliacijos ir nustatymai – jie atskiri kiekvienam adresui (`localhost:8080` ≠ `localhost:8081`) ir dingsta išvalius naršyklės duomenis.
- Iš interneto transliacijos rodomos per HLS (~2–5 s vėlavimas): WebRTC vaizdo srautas per tunelį neina.
- Įmonių tinkluose HTTPS ryšius dažnai pasirašo įmonės sertifikatas. `start-windows.bat` (`export-certs.ps1`) kiekvieną kartą perduoda Windows patikimus sertifikatus transliacijų serveriui – be jų serveris negalėtų paimti vaizdo iš https / wheps šaltinio, pvz. diab (žurnale – `x509: certificate signed by unknown authority`).
- Programa, atidaryta iš disko (`release\…html`), su serveriu neprisijungia – serverio funkcijoms atidarykite `http://localhost:8080`.

## Kūrimas

```bash
npm install
npm run dev          # kūrimo serveris
npm run build        # statinis build'as į dist/ (talpinti bet kuriame serveryje)
npm run build:single # vienas HTML failas į dist-single/
npm test             # skaičiavimų ir importų testai (node --test)
npm run lint         # ESLint: neapibrėžti / nenaudojami kintamieji
npm run check:i18n   # ar visi tekstai turi EN vertimą
```

Python testai: `PORTAL_NO_BG=1 pytest deploy/portal` (portalas, el. laiškai) ir `pytest deploy/odm` (ODM pakeitimai; reikia `numpy scipy trimesh`). Visa tai automatiškai paleidžiama GitHub Actions kiekvienam pakeitimui (`.github/workflows/ci.yml`), kartu – `patch.py` patikra su užfiksuota ODM versija.

Technologijos: [three.js](https://threejs.org), [three-mesh-bvh](https://github.com/gkjohnson/three-mesh-bvh) (greitas spindulių sekimas dideliems modeliams), Vite.

### Struktūra

- `src/viewer.js` – scena, kameros, atvaizdavimo režimai, taškų parinkimas, paviršiaus aukščių ėmimas
- `src/loaders.js` – failų įkėlimas (įskaitant LAS ir XYZ skaitytuvus, ZIP)
- `src/measurements.js` – matavimų tipai, skaičiavimai ir jų atvaizdavimas
- `src/compute.js` – geometrija: plotai, plokštumos, tūrio ir paviršiaus skaičiavimas tinkleliu, profiliai
- `src/main.js` – sąsajos „klijai“: įrankių valdymas, matavimų sąrašas, modelio įkėlimas, skydeliai, portalas, klaviatūra
- `src/app/` – programos dalys: `core.js` (bendri objektai – nustatymai, 3D peržiūra, matavimai, pranešimai), `report-ui.js` (PDF ataskaita), `measure-io.js` (CSV / JSON), `save.js` (išsaugojimas kompiuteryje, ODM rezultatai), `screenshot.js`, `compare-ui.js` (palyginimas su kita data), `checkpoints.js` (kontroliniai taškai, mastelis, išlyginimas), `ai-tools.js` (AI kontūras ir transporto aptikimas), `basemap-ui.js` (žemėlapis po modeliu)
- `src/style.css` – stiliai (tamsus režimas); Atea spalvos pagal atea.lt – `:root` kintamuosiuose (`--atea-green` #008B01, `--atea-graphite` #1F2326, `--atea-forest` #1D4629)
- `src/logo.js` – ATEA logotipas (vektorinis kontūras)
- `src/i18n.js`, `src/i18n.en.js` – kalbos perjungimas ir anglų kalbos žodynas (raktas – lietuviškas tekstas)
- `src/odm/` – nuotraukų EXIF/XMP skaitymas, projekto analizė, `geo.txt`, NodeODM klientas, rezultatų archyvo skaitymas srautu, sąsaja, nuotraukų peržiūra ir srities pasirinkimas (`preview.js`)
- `src/geo/` – LKS-94 / UTM projekcijos, UTM → LKS-94 perskaičiavimas, geoido modeliai, žemėlapis po modeliu (`basemap.js`)
- `deploy/` – Docker Compose: NodeODM + AI paslauga + MediaMTX (transliacijos) + portalas + nginx su programa (+ Cloudflare Tunnel)
- `deploy/engine/` – Atea variklis (GPU): grandinė (`pipeline.py`), georeferencija ir EXIF (`geo.py`), tinklas (`mesh.py`), tekstūra (`texturing.py`), ortofoto / DSM / DTM (`ortho.py`), LAZ ir kameros splatams (`export.py`), realistiškas vaizdas (`train.py`, `splat_io.py`, gsplat), NodeODM suderinamas API ir darbų eilė (`app.py`); testai su sintetiniu drono rinkiniu (`tests/`); `src/splat/` – realistiško vaizdo peržiūra (Spark)
- `deploy/portal/` – portalas: paskyros, sesijos, klientų duomenys, prieigos tikrinimas nginx'ui (`app.py`, testai – `test_portal.py`)
- `src/ortho/` – ortofoto (GeoTIFF) skaitymas dalimis ir piešimas žemėlapyje (`raster.js`, geotiff.js), peržiūra ir matavimai (`ui.js`)
- `src/portal/` – prisijungimas, kvietimai (`auth.js`), „Mano sritis“ skiltys ir klientų valdymas (`ui.js`), užsakymai su žemėlapiu (`orders.js`), failų peržiūra (`viewer.js`), API (`api.js`)
- `deploy/ai/` – vietinė AI paslauga (FastAPI: `/detect`, `/segment`, `/raster/lks94` – GeoTIFF perskaičiavimas į LKS-94)
- `src/ai/` – vaizdas iš viršaus AI modeliams ir AI paslaugos klientas
- `src/export.js` – 3D modelio išsaugojimas (OBJ su tekstūromis, GLB, LAS)
- `src/compare.js` – palyginimo modelis, pokyčių tinklelis, tūriai ir pokyčių žemėlapis
- `src/plan/` – skrydžio planavimas: kameros, GSD, maršrutas, KML / WPML / GeoJSON (`plan.js`), žemėlapis (`map.js`), sąsaja (`ui.js`)
- `src/live/` – tiesioginės transliacijos (AI aptikimas – `ai.js`): nuorodos atpažinimas ir MediaMTX klientas (`sources.js`), grotuvas su WebRTC / HLS / MJPEG, kadrais ir įrašymu (`player.js`), sąsaja (`ui.js`)
- `src/report/` – PDF ataskaita (jsPDF, įkeliama tik kuriant ataskaitą) ir šriftas
