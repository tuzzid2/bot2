import discord
from discord.ext import commands
from discord import app_commands
import os
import webserver
import aiohttp
from bs4 import BeautifulSoup


def cargar_variables_entorno():
    env_path = os.path.join(os.path.dirname(__file__), ".env")
    if not os.path.exists(env_path):
        return

    with open(env_path, encoding="utf-8") as archivo:
        for linea in archivo:
            linea = linea.strip()
            if not linea or linea.startswith("#") or "=" not in linea:
                continue
            clave, valor = linea.split("=", 1)
            os.environ.setdefault(clave.strip(), valor.strip().strip('"').strip("'"))


cargar_variables_entorno()
DISCORD_TOKEN = os.getenv("DISCORD_TOKEN")

# ============ CONFIGURACIÓN ============
TOKEN = DISCORD_TOKEN
if not TOKEN:
    raise RuntimeError("No se encontró el token de Discord. Define la variable de entorno DISCORD_TOKEN o crea un archivo .env con ese valor.")
CATEGORIA_TICKETS_ID = 1526351006487547935   # ID de la categoría donde se crean los tickets
STAFF_ROLE_ID = 1526350990138409121          # ID del rol de staff que puede ver los tickets
GUILD_ID = 1526350166108536972               # ID de tu servidor (para sincronizar comandos rápido)

intents = discord.Intents.default()
intents.message_content = True
bot = commands.Bot(command_prefix="!", intents=intents)


# ============ OBTENER IMAGEN DESDE NAMEMC ============
async def obtener_imagen_namemc(url: str) -> str | None:
    """Entra a la página de NameMC y extrae la imagen del render de la skin (meta og:image)."""
    headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}
    try:
        async with aiohttp.ClientSession(headers=headers) as session:
            async with session.get(url, timeout=aiohttp.ClientTimeout(total=10)) as resp:
                if resp.status != 200:
                    return None
                html = await resp.text()
    except Exception:
        return None

    soup = BeautifulSoup(html, "html.parser")
    tag = soup.find("meta", property="og:image")
    if tag and tag.get("content"):
        return tag["content"]
    return None


# ============ VISTA CON EL BOTÓN "COMPRAR" ============
class VentaView(discord.ui.View):
    def __init__(self, producto: str):
        super().__init__(timeout=None)  # timeout=None = el botón funciona para siempre
        self.producto = producto

    @discord.ui.button(label="Comprar", style=discord.ButtonStyle.success, emoji="🛒", custom_id="boton_comprar")
    async def comprar(self, interaction: discord.Interaction, button: discord.ui.Button):
        guild = interaction.guild
        categoria = guild.get_channel(CATEGORIA_TICKETS_ID)
        staff_role = guild.get_role(STAFF_ROLE_ID)

        # Evitar que un usuario abra 2 tickets del mismo producto a la vez
        nombre_canal = f"ticket-{interaction.user.name}".lower().replace(" ", "-")
        existente = discord.utils.get(guild.text_channels, name=nombre_canal)
        if existente:
            await interaction.response.send_message(
                f"Ya tienes un ticket abierto: {existente.mention}", ephemeral=True
            )
            return

        overwrites = {
            guild.default_role: discord.PermissionOverwrite(view_channel=False),
            interaction.user: discord.PermissionOverwrite(view_channel=True, send_messages=True, read_message_history=True),
            guild.me: discord.PermissionOverwrite(view_channel=True, send_messages=True),
        }
        if staff_role:
            overwrites[staff_role] = discord.PermissionOverwrite(view_channel=True, send_messages=True)

        canal = await guild.create_text_channel(
            name=nombre_canal,
            category=categoria,
            overwrites=overwrites,
            topic=f"Ticket de compra - Producto: {self.producto} - Usuario: {interaction.user.id}",
        )

        embed = discord.Embed(
            title="🎫 Ticket de compra creado",
            description=(
                f"Hola {interaction.user.mention}, gracias por tu interés en:\n"
                f"**{self.producto}**\n\n"
                f"Un miembro del staff te atenderá en breve. "
                f"Mientras tanto, indícanos tu método de pago preferido."
            ),
            color=discord.Color.green(),
        )
        await canal.send(
            content=f"{interaction.user.mention} {staff_role.mention if staff_role else ''}",
            embed=embed,
            view=CerrarTicketView(),
        )

        await interaction.response.send_message(
            f"✅ Tu ticket fue creado: {canal.mention}", ephemeral=True
        )


# ============ VISTA PARA CERRAR EL TICKET ============
class CerrarTicketView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="Cerrar ticket", style=discord.ButtonStyle.danger, emoji="🔒", custom_id="boton_cerrar")
    async def cerrar(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_message("Cerrando el ticket en 3 segundos...")
        import asyncio
        await asyncio.sleep(3)
        await interaction.channel.delete()


# ============ COMANDO /producto ============
@bot.tree.command(name="producto", description="Publica una cuenta/producto en venta con botón de compra")
@app_commands.describe(
    titulo="Título completo (ej: NombreCuenta (HYPIXEL MVP+) (330M SB NW) (LVL 78 BW))",
    ign="Nombre de usuario / IGN actual",
    bans="Cantidad de bans (ej: 0)",
    tags="Tags de la cuenta (ej: Hypixel MVP+)",
    fecha_registro="Fecha de registro (ej: xx/xx/xxxx)",
    cosmeticos="Cosméticos que tiene la cuenta (ej: 🎃 🎄 🎁)",
    namemc_url="Link de NameMC de la cuenta",
    precio="Precio (ej: R$ 49,90)",
    cuotas="Cantidad de cuotas/restam (ej: 3x R$ 16,63) - opcional",
    entrega_automatica="¿La entrega es automática?",
    imagen="Imagen manual (opcional). Si no la pones, se saca sola desde el link de NameMC",
)
async def producto(
    interaction: discord.Interaction,
    titulo: str,
    ign: str,
    bans: str,
    tags: str,
    fecha_registro: str,
    cosmeticos: str,
    namemc_url: str,
    precio: str,
    entrega_automatica: bool = True,
    cuotas: str = "0",
    imagen: discord.Attachment = None,
):
    # Le avisamos a Discord que la respuesta puede tardar (por la consulta a NameMC)
    await interaction.response.defer()

    embed = discord.Embed(title=titulo, color=discord.Color.blurple())

    if entrega_automatica:
        embed.add_field(name="\u200b", value="⚡ **Entrega Automática!**", inline=False)

    info = (
        f"**IGN:** {ign}\n"
        f"**Bans:** #{bans}\n"
        f"**Tags:** {tags}\n"
        f"**Fecha de registro:** {fecha_registro}\n"
        f"**Cosméticos:** {cosmeticos}\n"
        f"**NameMC:** [Click Aqui]({namemc_url})"
    )
    embed.add_field(name="\u200b", value=info, inline=False)

    embed.add_field(name="Valor", value=precio, inline=True)
    embed.add_field(name="Cuotas", value=cuotas, inline=True)

    # Prioridad: si subieron una imagen manual, se usa esa. Si no, se saca sola de NameMC.
    imagen_final = imagen.url if imagen else await obtener_imagen_namemc(namemc_url)
    if imagen_final:
        embed.set_image(url=imagen_final)

    embed.set_footer(
        text=f"Vendido por {interaction.user.display_name}",
        icon_url=interaction.user.display_avatar.url,
    )
    embed.timestamp = discord.utils.utcnow()

    view = VentaView(producto=titulo)
    await interaction.followup.send(embed=embed, view=view)


@bot.event
async def on_ready():
    # Registra las vistas persistentes para que los botones sigan funcionando tras reiniciar el bot
    bot.add_view(VentaView(producto="generico"))
    bot.add_view(CerrarTicketView())
    await bot.tree.sync()
    print(f"Conectado como {bot.user}")

if __name__ == "__main__":
    webserver.keep_alive()  # Inicia el servidor web para mantener el bot activo
    bot.run(TOKEN)
