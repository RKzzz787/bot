import discord
from discord import app_commands
from discord.ext import commands
from huggingface_hub import InferenceClient
import io
import asyncio
import logging
import os
from datetime import datetime, timedelta
import random
from typing import Optional, Dict, Any
import json

# Configurar logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# Configuración de tokens (mejor usar variables de entorno)
DISCORD_TOKEN = os.getenv("DISCORD_TOKEN", "MTQwMzEyMjg2NDE5NDA2NDQ1NA.GMBbNW.pmrMkU8HjWE2cveE0Fd6LKNuwFh9Au8uEmrIFk")
HUGGINGFACE_TOKEN = os.getenv("HUGGINGFACE_TOKEN", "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")

# Configuración del bot
CONFIG = {
    "max_prompt_length": 500,
    "cooldown_seconds": 15,
    "max_daily_uses": 50,
    "default_model": "stabilityai/stable-diffusion-xl-base-1.0",
    "backup_models": [
        "runwayml/stable-diffusion-v1-5",
        "CompVis/stable-diffusion-v1-4"
    ]
}

# Sistema de cooldown y límites de uso
user_cooldowns: Dict[int, datetime] = {}
user_daily_usage: Dict[str, Dict[str, int]] = {}

# Modelos disponibles
AVAILABLE_MODELS = {
    "xl": {
        "model": "stabilityai/stable-diffusion-xl-base-1.0",
        "name": "Stable Diffusion XL",
        "description": "Modelo premium con mejor calidad"
    },
    "standard": {
        "model": "runwayml/stable-diffusion-v1-5", 
        "name": "Stable Diffusion v1.5",
        "description": "Modelo estándar rápido"
    },
    "classic": {
        "model": "CompVis/stable-diffusion-v1-4",
        "name": "Stable Diffusion v1.4", 
        "description": "Modelo clásico confiable"
    }
}

# Inicializar cliente
def get_client(model_key: str = "xl"):
    model_info = AVAILABLE_MODELS.get(model_key, AVAILABLE_MODELS["xl"])
    return InferenceClient(
        model=model_info["model"],
        token=HUGGINGFACE_TOKEN
    )

# Configurar intents
intents = discord.Intents.default()
intents.message_content = True
intents.guilds = True

bot = commands.Bot(command_prefix="!", intents=intents)

# Utilidades
def check_cooldown(user_id: int) -> Optional[int]:
    """Verifica si el usuario está en cooldown"""
    if user_id in user_cooldowns:
        time_left = (user_cooldowns[user_id] - datetime.now()).total_seconds()
        if time_left > 0:
            return int(time_left)
    return None

def update_cooldown(user_id: int):
    """Actualiza el cooldown del usuario"""
    user_cooldowns[user_id] = datetime.now() + timedelta(seconds=CONFIG["cooldown_seconds"])

def check_daily_limit(user_id: int) -> tuple[int, bool]:
    """Verifica el límite diario del usuario"""
    today = datetime.now().strftime("%Y-%m-%d")
    user_key = str(user_id)
    
    if user_key not in user_daily_usage:
        user_daily_usage[user_key] = {}
    
    if today not in user_daily_usage[user_key]:
        user_daily_usage[user_key][today] = 0
    
    current_usage = user_daily_usage[user_key][today]
    can_use = current_usage < CONFIG["max_daily_uses"]
    
    return current_usage, can_use

def increment_daily_usage(user_id: int):
    """Incrementa el uso diario del usuario"""
    today = datetime.now().strftime("%Y-%m-%d")
    user_key = str(user_id)
    
    if user_key not in user_daily_usage:
        user_daily_usage[user_key] = {}
    if today not in user_daily_usage[user_key]:
        user_daily_usage[user_key][today] = 0
    
    user_daily_usage[user_key][today] += 1

def enhance_prompt(prompt: str, style: Optional[str] = None) -> str:
    """Mejora el prompt con palabras clave para mejor calidad"""
    quality_keywords = [
        "high quality", "detailed", "8k resolution", "masterpiece", 
        "professional", "sharp focus", "vibrant colors"
    ]
    
    style_presets = {
        "realistic": "photorealistic, ultra realistic, professional photography",
        "anime": "anime style, manga, japanese animation, cel shading",
        "artistic": "digital art, concept art, artwork, painting",
        "cinematic": "cinematic lighting, movie scene, dramatic",
        "vintage": "vintage style, retro, classic, film grain"
    }
    
    enhanced = prompt.strip()
    
    if style and style in style_presets:
        enhanced = f"{style_presets[style]}, {enhanced}"
    
    # Agregar palabras de calidad si no están presentes
    if not any(keyword in enhanced.lower() for keyword in ["high quality", "detailed", "masterpiece"]):
        quality = random.choice(quality_keywords[:3])
        enhanced = f"{enhanced}, {quality}"
    
    return enhanced

@bot.event
async def on_ready():
    try:
        synced = await bot.tree.sync()
        logger.info(f"Bot conectado como {bot.user}")
        logger.info(f"{len(synced)} comandos sincronizados")
        
        # Establecer actividad
        await bot.change_presence(
            activity=discord.Activity(
                type=discord.ActivityType.playing,
                name="/imagine"
            )
        )
    except Exception as e:
        logger.error(f"Error al sincronizar comandos: {e}")

@bot.tree.command(name="imagine", description="Genera una imagen a partir de un texto")
@app_commands.describe(
    prompt="Describe la imagen que quieres ver",
    model="Modelo de IA a usar (xl/standard/classic)",
    style="Estilo artístico (realistic/anime/artistic/cinematic/vintage)",
    private="Si la respuesta debe ser privada (solo tú la verás)"
)
@app_commands.choices(
    model=[
        app_commands.Choice(name="XL (Premium)", value="xl"),
        app_commands.Choice(name="Standard (Rápido)", value="standard"),
        app_commands.Choice(name="Classic (Confiable)", value="classic")
    ],
    style=[
        app_commands.Choice(name="Realista", value="realistic"),
        app_commands.Choice(name="Anime", value="anime"),
        app_commands.Choice(name="Artístico", value="artistic"),
        app_commands.Choice(name="Cinematográfico", value="cinematic"),
        app_commands.Choice(name="Vintage", value="vintage")
    ]
)
async def imagine(
    interaction: discord.Interaction, 
    prompt: str,
    model: str = "xl",
    style: Optional[str] = None,
    private: bool = False
):
    user_id = interaction.user.id
    
    # Validaciones iniciales
    if not prompt.strip():
        await interaction.response.send_message("Por favor proporciona una descripción para la imagen.", ephemeral=True)
        return
    
    if len(prompt) > CONFIG["max_prompt_length"]:
        await interaction.response.send_message(f"El prompt es demasiado largo. Máximo {CONFIG['max_prompt_length']} caracteres.", ephemeral=True)
        return
    
    # Verificar cooldown
    cooldown = check_cooldown(user_id)
    if cooldown:
        await interaction.response.send_message(f"Debes esperar {cooldown} segundos antes de generar otra imagen.", ephemeral=True)
        return
    
    # Verificar límite diario
    usage, can_use = check_daily_limit(user_id)
    if not can_use:
        await interaction.response.send_message(f"Has alcanzado tu límite diario de {CONFIG['max_daily_uses']} imágenes. Inténtalo mañana.", ephemeral=True)
        return
    
    await interaction.response.defer(ephemeral=private)
    
    try:
        # Obtener información del modelo
        model_info = AVAILABLE_MODELS.get(model, AVAILABLE_MODELS["xl"])
        client = get_client(model)
        
        # Mejorar el prompt
        enhanced_prompt = enhance_prompt(prompt, style)
        
        # Mensaje de estado
        status_embed = discord.Embed(
            title="Haciendo realidad tu estupidez...",
            description=f"**Modelo:** {model_info['name']}\n**Estilo:** {style or 'Automático'}\n**Uso diario:** {usage + 1}/{CONFIG['max_daily_uses']}",
            color=0xFFD700
        )
        await interaction.followup.send(embed=status_embed)
        
        # Generar imagen con reintentos
        max_retries = 3
        for attempt in range(max_retries):
            try:
                loop = asyncio.get_event_loop()
                image_data = await asyncio.wait_for(
                    loop.run_in_executor(
                        None,
                        lambda: client.text_to_image(
                            enhanced_prompt,
                            guidance_scale=7.5,
                            height=512,
                            width=512,
                            num_inference_steps=25
                        )
                    ),
                    timeout=120  # 2 minutos de timeout
                )
                break
            except asyncio.TimeoutError:
                if attempt == max_retries - 1:
                    raise Exception("Tiempo de espera agotado después de múltiples intentos")
                await asyncio.sleep(2)
            except Exception as e:
                if attempt == max_retries - 1:
                    raise e
                # Intentar con modelo de respaldo
                if attempt < len(CONFIG["backup_models"]):
                    backup_model = CONFIG["backup_models"][attempt]
                    client = InferenceClient(model=backup_model, token=HUGGINGFACE_TOKEN)
                await asyncio.sleep(2)
        
        # Verificar datos de imagen
        if image_data is None:
            await interaction.followup.send("No se pudo generar la imagen. Inténtalo de nuevo.")
            return
        
        # Procesar imagen
        if hasattr(image_data, 'save'):
            image_bytes = io.BytesIO()
            image_data.save(image_bytes, format='PNG')
            image_bytes.seek(0)
        else:
            image_bytes = io.BytesIO(image_data)
        
        # Crear embed de resultado
        result_embed = discord.Embed(
            title="Imagen Generada Exitosamente",
            color=0x00FF00,
            timestamp=datetime.now()
        )
        result_embed.add_field(name="Prompt Original", value=f"```{prompt[:100]}{'...' if len(prompt) > 100 else ''}```", inline=False)
        result_embed.add_field(name="Modelo", value=model_info['name'], inline=True)
        result_embed.add_field(name="Estilo", value=style or "Automático", inline=True)
        result_embed.add_field(name="Usuario", value=interaction.user.mention, inline=True)
        result_embed.set_image(url="attachment://generated_image.png")
        result_embed.set_footer(text=f"Uso diario: {usage + 1}/{CONFIG['max_daily_uses']}")
        
        file = discord.File(image_bytes, filename="generated_image.png")
        await interaction.followup.send(embed=result_embed, file=file)
        
        # Actualizar contadores
        update_cooldown(user_id)
        increment_daily_usage(user_id)
        
        logger.info(f"Imagen generada para {interaction.user.name} - Prompt: {prompt[:50]}...")
        
    except Exception as e:
        logger.error(f"Error detallado: {e}")
        
        error_embed = discord.Embed(
            title="Error al generar imagen",
            color=0xFF0000,
            timestamp=datetime.now()
        )
        
        # Mensajes de error específicos
        if "rate limit" in str(e).lower():
            error_embed.description = "Límite de uso de la API alcanzado. Inténtalo en unos minutos."
        elif "timeout" in str(e).lower() or "agotado" in str(e).lower():
            error_embed.description = "⏱Tiempo de espera agotado. Intenta con un prompt más simple o usa otro modelo."
        elif "token" in str(e).lower() or "unauthorized" in str(e).lower():
            error_embed.description = "Error de autenticación. Contacta al administrador del bot."
        elif "nsfw" in str(e).lower() or "safety" in str(e).lower():
            error_embed.description = "Contenido detectado como inapropiado. Modifica tu descripción."
        else:
            error_embed.description = f"Error técnico: {str(e)[:100]}...\n\nInténtalo de nuevo en unos momentos."
        
        await interaction.followup.send(embed=error_embed)

@bot.tree.command(name="models", description="Ver modelos de IA disponibles")
async def models_command(interaction: discord.Interaction):
    embed = discord.Embed(
        title="Modelos de IA Disponibles",
        description="Elige el modelo que mejor se adapte a tus necesidades:",
        color=0x0099FF
    )
    
    for key, info in AVAILABLE_MODELS.items():
        embed.add_field(
            name=f"**{info['name']}** (`{key}`)",
            value=f"• {info['description']}\n• Comando: `/imagine model:{key}`",
            inline=False
        )
    
    embed.set_footer(text="Tip: El modelo XL ofrece la mejor calidad pero puede ser más lento")
    await interaction.response.send_message(embed=embed)

@bot.tree.command(name="stats", description="Ver tus estadísticas de uso")
async def stats_command(interaction: discord.Interaction):
    user_id = str(interaction.user.id)
    today = datetime.now().strftime("%Y-%m-%d")
    
    daily_usage = 0
    if user_id in user_daily_usage and today in user_daily_usage[user_id]:
        daily_usage = user_daily_usage[user_id][today]
    
    remaining = CONFIG["max_daily_uses"] - daily_usage
    cooldown = check_cooldown(interaction.user.id)
    
    embed = discord.Embed(
        title="📊 Tus Estadísticas",
        color=0x9932CC,
        timestamp=datetime.now()
    )
    
    embed.add_field(name="Uso Hoy", value=f"{daily_usage}/{CONFIG['max_daily_uses']}", inline=True)
    embed.add_field(name="Restante", value=str(remaining), inline=True)
    embed.add_field(name="Cooldown", value=f"{cooldown}s" if cooldown else "Listo", inline=True)
    
    # Calcular total semanal
    week_total = 0
    if user_id in user_daily_usage:
        for day_usage in user_daily_usage[user_id].values():
            week_total += day_usage
    
    embed.add_field(name="📅 Total Generado", value=str(week_total), inline=True)
    embed.set_thumbnail(url=interaction.user.display_avatar.url)
    
    await interaction.response.send_message(embed=embed, ephemeral=True)

@bot.tree.command(name="help", description="Guía completa")
async def help_command(interaction: discord.Interaction):
    embed = discord.Embed(
        title="Guía Completa del Bot",
        description="Todo lo que necesitas saber para crear imágenes increíbles:",
        color=0x00D4AA
    )
    
    embed.add_field(
        name="Comando Principal",
        value="`/imagine prompt:tu descripción`\nGenera una imagen basada en tu texto",
        inline=False
    )
    
    embed.add_field(
        name="Opciones Avanzadas",
        value="• `model:` Elige el modelo de IA\n• `style:` Aplica un estilo artístico\n• `private:` Hace la respuesta privada",
        inline=False
    )
    
    embed.add_field(
        name="Consejos para Mejores Resultados",
        value="• Sé específico y descriptivo\n• Menciona colores, iluminación y estilo\n• Usa inglés para mejor precisión\n• Evita prompts muy largos (>500 caracteres)",
        inline=False
    )
    
    embed.add_field(
        name="Otros Comandos",
        value="`/models` - Ver modelos disponibles\n`/stats` - Ver tus estadísticas\n`/examples` - Ver ejemplos de prompts",
        inline=False
    )
    
    embed.add_field(
        name="Límites",
        value=f"• {CONFIG['max_daily_uses']} imágenes por día\n• {CONFIG['cooldown_seconds']} segundos entre usos\n• Máximo {CONFIG['max_prompt_length']} caracteres por prompt",
        inline=False
    )
    
    embed.set_footer(text="¡Experimenta con diferentes estilos y modelos!")
    await interaction.response.send_message(embed=embed)

@bot.tree.command(name="examples", description="💡 Ver ejemplos de prompts exitosos")
async def examples_command(interaction: discord.Interaction):
    examples = [
        {
            "category": "Paisajes",
            "prompts": [
                "mountain lake at sunset, reflection, peaceful",
                "cyberpunk city skyline, neon lights, rain",
                "ancient forest, mystical fog, sunbeams"
            ]
        },
        {
            "category": "Personajes", 
            "prompts": [
                "elegant woman in victorian dress, portrait",
                "cyberpunk warrior, futuristic armor, neon",
                "cute robot companion, friendly design"
            ]
        },
        {
            "category": "Artístico",
            "prompts": [
                "abstract geometric shapes, vibrant colors",
                "steampunk airship, brass and copper details",
                "minimalist zen garden, stones and sand"
            ]
        }
    ]
    
    embed = discord.Embed(
        title="Ejemplos de Prompts",
        description="Inspírate con estos ejemplos comprobados:",
        color=0xFFB347
    )
    
    for example in examples:
        prompts_text = "\n".join([f"• `{prompt}`" for prompt in example["prompts"]])
        embed.add_field(
            name=example["category"],
            value=prompts_text,
            inline=False
        )
    
    embed.add_field(
        name="Consejos Extra",
        value="• Combina estilos: `anime style, cyberpunk city`\n• Especifica calidad: `high quality, detailed`\n• Menciona iluminación: `soft lighting, golden hour`",
        inline=False
    )
    
    await interaction.response.send_message(embed=embed)

# Comando solo para administradores
@bot.tree.command(name="admin_stats", description="Estadísticas del bot (Solo administradores)")
@app_commands.default_permissions(administrator=True)
async def admin_stats(interaction: discord.Interaction):
    if not interaction.user.guild_permissions.administrator:
        await interaction.response.send_message("Solo los administradores pueden usar este comando.", ephemeral=True)
        return
    
    total_users = len(user_daily_usage)
    today = datetime.now().strftime("%Y-%m-%d")
    today_usage = sum(
        usage.get(today, 0) 
        for usage in user_daily_usage.values()
    )
    
    embed = discord.Embed(
        title="Estadísticas del Bot",
        color=0xFF6B6B,
        timestamp=datetime.now()
    )
    
    embed.add_field(name="Usuarios Totales", value=str(total_users), inline=True)
    embed.add_field(name="Imágenes Hoy", value=str(today_usage), inline=True)
    embed.add_field(name="Servidores", value=str(len(bot.guilds)), inline=True)
    
    await interaction.response.send_message(embed=embed, ephemeral=True)

# Manejo de errores mejorado
@bot.event
async def on_app_command_error(interaction: discord.Interaction, error: app_commands.AppCommandError):
    logger.error(f"Error en comando: {error}")
    
    if isinstance(error, app_commands.CommandOnCooldown):
        await interaction.response.send_message(f"Comando en cooldown. Inténtalo en {error.retry_after:.1f} segundos.", ephemeral=True)
    elif isinstance(error, app_commands.MissingPermissions):
        await interaction.response.send_message( "No tienes permisos para usar este comando.", ephemeral=True)
    else:
        if not interaction.response.is_done():
            await interaction.response.send_message("Ocurrió un error inesperado. Inténtalo de nuevo.", ephemeral=True)

# Evento de nuevos miembros
@bot.event
async def on_member_join(member):
    embed = discord.Embed(
        title=f"¡Bienvenido {member.display_name}! 🎉",
        description="¡Usa `/help` para empezar a crear imágenes increíbles!",
        color=0x00FF00
    )
    
    if member.guild.system_channel:
        await member.guild.system_channel.send(embed=embed)

if __name__ == "__main__":
    # Verificación de configuración
    if not DISCORD_TOKEN or DISCORD_TOKEN == "YOUR_TOKEN_HERE":
        logger.error("Token de Discord no configurado")
    elif not HUGGINGFACE_TOKEN or HUGGINGFACE_TOKEN == "YOUR_TOKEN_HERE":
        logger.error("Token de Hugging Face no configurado") 
    else:
        logger.info("Iniciando bot...")
        bot.run(DISCORD_TOKEN)
