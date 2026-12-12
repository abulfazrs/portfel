# Portfel

Telefonda app kimi açılan portfel cədvəli: mövqelər, bazar qiyməti, mənfəət / zərər.

- `site/` – dərc olunan səhifə. Mövqelər yalnız istifadəçinin öz cihazında saxlanılır, bura yüklənmir.
- `site/icons/` – loqolar (mənbə: CoinGecko, Parqet; loqolar öz sahiblərinə məxsusdur).
- `tools/prices.py` – səhmlərin son qiymətini gündə bir dəfə `site/data.json`-a yazır (Yahoo Finance). Kripto qiymətini app özü canlı götürür.
  Həftədə bir dəfə 1 illik günlük gəlirləri də `site/hist.js`-ə yazır (Yahoo Finance, Binance). Portfellə korrelyasiya bundan cihazın özündə hesablanır.
- `.github/workflows/update.yml` – qiymətləri təzələyir və səhifəni dərc edir.

Burada bazar analizi və ya tövsiyə yoxdur. Qiymətlər gecikə bilər.
