import discord
from discord.ext import commands
from discord import app_commands
import asyncio
import os
import yt_dlp

# ══════════════════════════════════════════
#              CONFIGURATION
# ══════════════════════════════════════════
TOKEN = os.environ.get("DISCORD_TOKEN_MUSIC")

intents = discord.Intents.default()
intents.members = True
intents.message_content = True

bot = commands.Bot(command_prefix="!", intents=intents)
# ✅ FIX #5 : suppression de `tree = bot.tree` (alias inutile), on utilise bot.tree directement

# ══════════════════════════════════════════
#              READY
# ══════════════════════════════════════════
@bot.event
async def on_ready():
    await bot.tree.sync()
    print(f"✅ Bot musique connecté en tant que {bot.user}")
    print(f"📡 Serveurs : {len(bot.guilds)}")
    print(f"🔄 Commandes sync : {[c.name for c in bot.tree.get_commands()]}")

# ══════════════════════════════════════════
#         🎵 MUSIQUE
# ══════════════════════════════════════════
YDL_OPTIONS = {
    "format": "bestaudio/best",
    "noplaylist": True,
    "quiet": False,
    "default_search": "ytsearch",
    "source_address": "0.0.0.0",
    "cookiefile": "cookies.txt",
    # js_runtimes retiré ← yt-dlp détecte Node.js tout seul
    "http_headers": {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    },
}

FFMPEG_OPTIONS = {
    "before_options": "-reconnect 1 -reconnect_streamed 1 -reconnect_delay_max 5 -allowed_extensions ALL",
    "options": "-vn",
}

MAX_QUEUE_SIZE = 50  # ✅ FIX #4 : limite la file d'attente

music_queues: dict[int, list] = {}


def get_queue(guild_id: int) -> list:
    if guild_id not in music_queues:
        music_queues[guild_id] = []
    return music_queues[guild_id]


async def play_next(guild: discord.Guild, channel: discord.TextChannel):
    print(f"[play_next] Appelé pour guild {guild.id}")
    vc = guild.voice_client

    if not vc:
        print("[play_next] Pas de voice client, abandon")
        return

    # ✅ FIX #2 : boucle while au lieu de récursion → évite RecursionError si plusieurs extractions échouent
    while True:
        queue = get_queue(guild.id)

        if not queue:
            await channel.send("✅ File d'attente terminée, déconnexion du vocal.")
            await vc.disconnect()
            return

        song = queue.pop(0)
        print(f"[play_next] Lecture de : {song['title']}")

        # ✅ FIX #1 : get_running_loop() au lieu de get_event_loop() (déprécié en Python 3.10+)
        loop = asyncio.get_running_loop()
        try:
            print(f"[play_next] Re-extraction URL pour : {song['webpage_url']}")
            with yt_dlp.YoutubeDL(YDL_OPTIONS) as ydl:
                # ✅ FIX #6 : timeout 30s pour éviter un freeze infini sur yt_dlp
                info = await asyncio.wait_for(
                    loop.run_in_executor(
                        None, lambda: ydl.extract_info(song["webpage_url"], download=False)
                    ),
                    timeout=30.0
                )
            if info and "entries" in info:
                info = info["entries"][0]
            fresh_url = info["url"]
            print(f"[play_next] URL ok | protocol: {info.get('protocol', '?')} | ext: {info.get('ext', '?')}")
        except asyncio.TimeoutError:
            print(f"[play_next] Timeout pour : {song['title']}")
            await channel.send(f"❌ Timeout lors du chargement de **{song['title']}**, passage au suivant...")
            continue  # passe à la prochaine musique sans récursion
        except Exception as e:
            print(f"[play_next] Erreur extraction : {type(e).__name__}: {e}")
            await channel.send(f"❌ Impossible de récupérer l'audio : `{e}`")
            continue  # passe à la prochaine musique sans récursion

        def after_playing(error):
            if error:
                print(f"[after_playing] Erreur : {error}")
            fut = asyncio.run_coroutine_threadsafe(play_next(guild, channel), bot.loop)
            try:
                fut.result()
            except Exception as e:
                print(f"[after_playing] Erreur play_next : {e}")

        source = discord.FFmpegPCMAudio(fresh_url, **FFMPEG_OPTIONS)
        source = discord.PCMVolumeTransformer(source, volume=1.0)
        vc.play(source, after=after_playing)
        print("[play_next] vc.play() lancé")

        embed = discord.Embed(
            title="🎵 En cours de lecture",
            description=f"**{song['title']}**",
            color=discord.Color.green(),
        )
        embed.set_footer(text=f"Demandé par {song['requester']}")
        await channel.send(embed=embed)
        return  # sortie normale après avoir lancé la lecture


async def extract_song(recherche: str, requester: str) -> dict | None:
    print(f"[extract_song] Début extraction : '{recherche}'")
    # ✅ FIX #1 : get_running_loop() au lieu de get_event_loop()
    loop = asyncio.get_running_loop()

    try:
        query = f"ytsearch:{recherche}" if not recherche.startswith("http") else recherche
        print(f"[extract_song] Query : {query}")
        with yt_dlp.YoutubeDL(YDL_OPTIONS) as ydl:
            # ✅ FIX #6 : timeout 30s
            info = await asyncio.wait_for(
                loop.run_in_executor(
                    None,
                    lambda: ydl.extract_info(query, download=False)
                ),
                timeout=30.0
            )
            if info and "entries" in info:
                info = info["entries"][0]
            if not info:
                raise ValueError("Aucun résultat")
        print(f"[extract_song] OK : {info.get('title')} | protocol: {info.get('protocol')} | ext: {info.get('ext')}")
        return {
            "title": info.get("title", "Titre inconnu"),
            "url": info["url"],
            "webpage_url": info.get("webpage_url", recherche),
            "requester": requester,
        }
    except asyncio.TimeoutError:
        print(f"[extract_song] Timeout pour : {recherche}")
    except Exception as e:
        print(f"[extract_song] Erreur : {type(e).__name__}: {e}")

    return None


# ══════════════════════════════════════════
#         COMMANDES SLASH
# ══════════════════════════════════════════

@bot.tree.command(name="play", description="Joue une musique depuis YouTube (titre ou URL)")
@app_commands.describe(recherche="Nom de la musique ou URL YouTube")
async def play(interaction: discord.Interaction, recherche: str):
    print(f"[/play] Commande reçue de {interaction.user} : '{recherche}'")

    if not interaction.user.voice or not interaction.user.voice.channel:
        await interaction.response.send_message("❌ Tu dois être dans un salon vocal !", ephemeral=True)
        return

    # ✅ FIX #3 : vérification que le channel n'est pas None
    if not interaction.channel:
        await interaction.response.send_message("❌ Impossible de déterminer le salon textuel.", ephemeral=True)
        return

    await interaction.response.defer()
    print("[/play] Defer ok")

    voice_channel = interaction.user.voice.channel
    vc = interaction.guild.voice_client

    if vc is None:
        print(f"[/play] Connexion au salon : {voice_channel}")
        vc = await voice_channel.connect()
    elif vc.channel != voice_channel:
        await vc.move_to(voice_channel)

    print("[/play] Appel extract_song...")
    song = await extract_song(recherche, str(interaction.user.display_name))

    if not song:
        print("[/play] extract_song a retourné None")
        await interaction.followup.send("❌ Impossible de trouver cette musique.", ephemeral=True)
        return

    print(f"[/play] Musique trouvée : {song['title']}")
    queue = get_queue(interaction.guild.id)

    # ✅ FIX #4 : limite la taille de la file
    if len(queue) >= MAX_QUEUE_SIZE:
        await interaction.followup.send(f"❌ La file d'attente est pleine ({MAX_QUEUE_SIZE} musiques max).", ephemeral=True)
        return

    if vc.is_playing() or vc.is_paused():
        queue.append(song)
        embed = discord.Embed(
            title="📋 Ajouté à la file d'attente",
            description=f"**{song['title']}**\nPosition : **#{len(queue)}**",
            color=discord.Color.blurple(),
        )
        embed.set_footer(text=f"Demandé par {song['requester']}")
        await interaction.followup.send(embed=embed)
    else:
        queue.insert(0, song)
        await interaction.followup.send("▶️ Chargement en cours...", ephemeral=True)
        print("[/play] Appel play_next...")
        await play_next(interaction.guild, interaction.channel)


@bot.tree.command(name="skip", description="Passe à la musique suivante")
async def skip(interaction: discord.Interaction):
    vc = interaction.guild.voice_client
    if not vc or not vc.is_playing():
        await interaction.response.send_message("❌ Aucune musique en cours.", ephemeral=True)
        return
    vc.stop()
    await interaction.response.send_message("⏭️ Musique passée !")


@bot.tree.command(name="stop", description="Arrête la musique et vide la file d'attente")
async def stop(interaction: discord.Interaction):
    vc = interaction.guild.voice_client
    if not vc:
        await interaction.response.send_message("❌ Le bot n'est pas dans un vocal.", ephemeral=True)
        return
    get_queue(interaction.guild.id).clear()
    await vc.disconnect()
    await interaction.response.send_message("⏹️ Musique arrêtée et file vidée.")


@bot.tree.command(name="pause", description="Met la musique en pause")
async def pause(interaction: discord.Interaction):
    vc = interaction.guild.voice_client
    if not vc or not vc.is_playing():
        await interaction.response.send_message("❌ Aucune musique en cours.", ephemeral=True)
        return
    vc.pause()
    await interaction.response.send_message("⏸️ Musique en pause.")


@bot.tree.command(name="resume", description="Reprend la musique après une pause")
async def resume(interaction: discord.Interaction):
    vc = interaction.guild.voice_client
    if not vc or not vc.is_paused():
        await interaction.response.send_message("❌ La musique n'est pas en pause.", ephemeral=True)
        return
    vc.resume()
    await interaction.response.send_message("▶️ Lecture reprise.")


@bot.tree.command(name="queue", description="Affiche la file d'attente")
async def queue_cmd(interaction: discord.Interaction):
    queue = get_queue(interaction.guild.id)
    vc = interaction.guild.voice_client

    if not queue and (not vc or not vc.is_playing()):
        await interaction.response.send_message("📋 La file d'attente est vide.", ephemeral=True)
        return

    description = ""
    if vc and vc.is_playing():
        description += "**▶️ En cours :** (voir le message de lecture)\n\n"
    if queue:
        for i, song in enumerate(queue, 1):
            description += f"`{i}.` **{song['title']}** — demandé par {song['requester']}\n"
    else:
        description += "*Aucune musique en attente.*"

    embed = discord.Embed(title="📋 File d'attente", description=description, color=discord.Color.blurple())
    await interaction.response.send_message(embed=embed)


@bot.tree.command(name="volume", description="Règle le volume (0-200)")
@app_commands.describe(niveau="Niveau de volume entre 0 et 200")
async def volume(interaction: discord.Interaction, niveau: int):
    vc = interaction.guild.voice_client
    if not vc or not vc.is_playing():
        await interaction.response.send_message("❌ Aucune musique en cours.", ephemeral=True)
        return
    if not 0 <= niveau <= 200:
        await interaction.response.send_message("❌ Le volume doit être entre 0 et 200.", ephemeral=True)
        return
    if isinstance(vc.source, discord.PCMVolumeTransformer):
        vc.source.volume = niveau / 100
    await interaction.response.send_message(f"🔊 Volume réglé à **{niveau}%**.")


# ══════════════════════════════════════════
#         GESTION DES ERREURS
# ══════════════════════════════════════════
@bot.tree.error
async def on_app_command_error(interaction: discord.Interaction, error: app_commands.AppCommandError):
    print(f"[app_command_error] {type(error).__name__}: {error}")
    msg = f"❌ Erreur : {str(error)}"
    try:
        if interaction.response.is_done():
            await interaction.followup.send(msg, ephemeral=True)
        else:
            await interaction.response.send_message(msg, ephemeral=True)
    except Exception:
        pass


# ══════════════════════════════════════════
#              LANCEMENT
# ══════════════════════════════════════════
bot.run(TOKEN)
