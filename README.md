# Portfel

Telefonda app kimi açılan portfel cədvəli: mövqelər, bazar qiyməti, mənfəət / zərər.

- `site/` – dərc olunan səhifə. Mövqelər yalnız istifadəçinin öz cihazında saxlanılır, bura yüklənmir.
- `site/icons/` – kripto loqoları (mənbə: CoinGecko; loqolar öz layihələrinə məxsusdur).
- `tools/prices.py` – səhmlərin son qiymətini gündə bir dəfə `site/data.json`-a yazır (Yahoo Finance). Kripto qiymətini app özü canlı götürür.
- `.github/workflows/update.yml` – qiymətləri təzələyir və səhifəni dərc edir.

Burada bazar analizi və ya tövsiyə yoxdur. Qiymətlər gecikə bilər.
