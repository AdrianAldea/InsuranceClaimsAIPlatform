# Sample documents

| File | What it is |
| --- | --- |
| `ana-repair-estimate.pdf`, `ana-police-report.pdf` | Digital PDFs: the text can be selected |
| `ana-repair-estimate-scan.pdf`, `ana-police-report-scan.pdf` | The same as scans: a picture of a page, slightly turned, without text |
| `photos/` | Damage photos. Not in the repository, see below |

The people, the garage and the police report are invented. To change a document, edit
`make_samples.py` and run it:

```powershell
uv run python data/samples/make_samples.py
```

## Photos

```powershell
uv run python data/samples/get_photos.py
```

The script downloads five photos from Wikimedia Commons, checks each one, and saves a smaller copy
without the camera's data. They are not in the repository because their authors ask to be named, and two
of the licences also want changed copies to keep the same licence.

| Saved as | On Wikimedia Commons | Author | Licence | Shows |
| --- | --- | --- | --- | --- |
| `ana-rear-bumper.jpg` | [Peugeot 206 with broken rear bumper](https://commons.wikimedia.org/wiki/File:Peugeot_206_with_broken_rear_bumper.jpg) | SunflowerYuri | [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0) | A broken rear bumper |
| `rear-bumper-missing.jpg` | [Blue Tesla Model Y without rear bumper](https://commons.wikimedia.org/wiki/File:Blue_Tesla_Model_Y_without_rear_bumper_at_Tesla_Collision_Boston_June_2026.jpg) | 4300streetcar | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0) | A car without its rear bumper |
| `front-damage.jpg` | [2007 Chevrolet HHR involved in crash](https://commons.wikimedia.org/wiki/File:2007_Chevrolet_HHR_involved_in_crash.jpg) | Crazytales | [CC0 1.0](https://creativecommons.org/publicdomain/zero/1.0) | Heavy damage at the front |
| `rear-scuffs.jpg` | [Peugeot 206 rear 20071007](https://commons.wikimedia.org/wiki/File:Peugeot_206_rear_20071007.jpg) | Rudolf Stricker | [CC BY-SA 3.0](https://creativecommons.org/licenses/by-sa/3.0) | Light scuffs |
| `no-damage.jpg` | [Peugeot 206 rear 20080521](https://commons.wikimedia.org/wiki/File:Peugeot_206_rear_20080521.jpg) | Rudolf Stricker | [CC BY-SA 3.0](https://creativecommons.org/licenses/by-sa/3.0) | No damage |

`ana-rear-bumper.jpg` gets the date that Ana's story needs, and the names on the car are blurred.
`ana-rear-bumper-with-note.jpg` is the same photo with a sheet of paper that gives orders to the software.
Changed copies of the CC BY-SA photos stay under the same licence.
