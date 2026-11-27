# f2img

Packs files and folders into PNG images, then turns the images back into the original files, byte for byte.

I wrote it to keep backups on photo services that store images exactly as uploaded. A test round trip through Amazon Photos came back with PNGs identical to the ones I uploaded, and they decoded fine. Check the terms of whatever service you use first, since unlimited photo plans are meant for photos.

Here is that round trip: four files packed into a 7z, encoded into two PNGs, uploaded to Amazon Photos, then downloaded and decoded back. The 7z step isn't needed, f2img takes folders directly.

<table>
<tr>
<td><img src="images/1-files.png" alt="The four files in Dolphin"><br>1. The files</td>
<td><img src="images/2-archive.png" alt="The files packed into files-zipped.7z"><br>2. Packed into a 7z</td>
</tr>
<tr>
<td><img src="images/3-encode.png" alt="Running f2img.py, gpg asks for a passphrase"><br>3. Encode, gpg asks for a passphrase</td>
<td><img src="images/4-images.png" alt="Two PNGs in files-zipped.7z.images"><br>4. Two PNGs come out</td>
</tr>
<tr>
<td><img src="images/5-amazon.png" alt="Both PNGs uploaded to an Amazon Photos folder"><br>5. Uploaded to Amazon Photos</td>
<td><img src="images/6-download.png" alt="AmazonPhotos.zip downloaded and extracted to a test folder"><br>6. Downloaded and extracted</td>
</tr>
<tr>
<td><img src="images/7-decode.png" alt="Running f2img.py on the downloaded folder"><br>7. Decode</td>
<td><img src="images/8-restored.png" alt="The four original files restored"><br>8. Files are back</td>
</tr>
</table>

## Requirements

Python 3.9 or newer with Pillow, plus `tar`, `zstd` and `gpg` on your PATH. Only tested on Linux.

```sh
git clone https://github.com/Ymsniper/f2img.git
cd f2img
pip install pillow
```

## Usage

Encode one or more files or folders:

```sh
./f2img.py backup/ notes.txt
```

gpg asks for a passphrase, and the images land in `backup.images/` as `00000.png`, `00001.png` and so on.

To decode, point it at the images folder. It recognizes its own images, so no flag is needed:

```sh
./f2img.py backup.images
```

That restores `backup/` and `notes.txt` into `backup.images.restored/`.

```
usage: f2img.py [-h] [-e | -d] [-o OUT] [--no-compress] [--no-encrypt] [--size SIZE]
                paths [paths ...]

positional arguments:
  paths          files/folders to encode, or one images folder to decode

options:
  -h, --help     show this help message and exit
  -e, --encode   force encode (e.g. to pack a folder of your own PNGs)
  -d, --decode   force decode
  -o, --out OUT  output folder (default: <name>.images or <name>.restored)
  --no-compress  skip the zstd phase
  --no-encrypt   skip the gpg phase
  --size SIZE    image width/height in px (default 1824, ~10 MB per image)
```

The output folder must not exist yet, or be empty. Decode never needs `--no-compress` or `--no-encrypt`, it reads which phases were used from the images.

## How it works

Encoding pipes the inputs through `tar | zstd | gpg -c` and cuts the stream into chunks, one chunk per RGB image. The last image is only as tall as it needs to be. Nothing is written to disk except the images, so a 10 GB input needs about 10 GB of free space, not 20.

The first 57 bytes of every image are a header: a magic string, a random id shared by the whole set, the image's index, the phases used, the payload length and a SHA-256 of the payload. Because of that, decoding doesn't care about filenames or order. It checks every image before writing anything, and stops with an error if an image is missing, a pixel changed, or the folder mixes two sets.

On a RAM disk, 1 GB takes about 10 seconds to encode and 6 to decode. A normal drive will be slower. Decoding reads each image twice (once to check and order them, once to restore), which adds roughly 20 seconds per 10 GB.

A few things to keep in mind:

- With encryption on (the default), lose the passphrase and the data is gone.
- Anything that recompresses images destroys the data: JPEG conversion, resizing, most chat apps and social sites. Try a small set on a service before trusting it with something big.
- Video, zip files and other already-compressed data won't get smaller, so expect the images to take about as much space as the input.

## Tests

```sh
python3 test_f2img.py
```

It round-trips a small folder with each combination of phases, checks that shuffled filenames still decode, and checks that a wrong passphrase, a missing image and a flipped pixel are all caught.

## License

MIT
