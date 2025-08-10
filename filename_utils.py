# filename_utils.py
import os
import re
import ffmpeg
import logging

# Set up logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

def log_clean_step(step_name, original, cleaned, extra_info=None):
    """Helper function to log cleaning steps with before/after comparison"""
    logger.debug(f"[Clean Step] {step_name}:")
    logger.debug(f"  Original: {original}")
    logger.debug(f"  Cleaned:  {cleaned}")
    if extra_info:
        logger.debug(f"  Info:     {extra_info}")

def detect_audio_tracks(filepath):
    """Detect audio tracks and return language info"""
    try:
        probe = ffmpeg.probe(filepath)
        audio_tracks = [s for s in probe['streams'] if s['codec_type'] == 'audio']
        
        # Count unique languages
        languages = set()
        for track in audio_tracks:
            lang = track.get('tags', {}).get('language', 'und').lower()
            if lang != 'und':
                languages.add(lang)
        
        return {
            'count': len(audio_tracks),
            'languages': sorted(languages) if languages else None
        }
    except Exception as e:
        logger.error(f"Error detecting audio tracks: {e}")
        return {'count': 1, 'languages': None}

def detect_subtitles(filepath):
    """Detect subtitles and return language info"""
    try:
        probe = ffmpeg.probe(filepath)
        sub_tracks = [s for s in probe['streams'] if s['codec_type'] == 'subtitle']
        
        # Find English subtitles
        has_eng_subs = False
        for track in sub_tracks:
            lang = track.get('tags', {}).get('language', 'und').lower()
            if lang == 'eng':
                has_eng_subs = True
                break
        
        return {
            'count': len(sub_tracks),
            'has_eng': has_eng_subs
        }
    except Exception as e:
        logger.error(f"Error detecting subtitles: {e}")
        return {'count': 0, 'has_eng': False}

def generate_output_filename(filename, resolution, encoder_name, rename_pattern, branding_tag):
    """
    Generate clean filenames while preserving title structure and fixing common issues.
    Handles both regular series/movies and anime releases with group tags.
    """
    # Extract just the basename if a full path was provided
    original_filename = filename
    if os.path.sep in filename:
        filepath = filename
        filename = os.path.basename(filename)
    else:
        filepath = None

    logger.info(f"Starting filename cleaning for: {filename}")

    # Check for REPACK indicator before cleaning (supports Repack, REPACK, etc.)
    repack_match = re.search(r'(repack)', filename, re.IGNORECASE)
    repack_tag = f".REPACK" if repack_match else ""
    if repack_match:
        logger.debug(f"Found REPACK indicator at position {repack_match.start()}")

    # Normalize the encoder name for comparison
    encoder_lower = encoder_name.lower()
    
    # Comprehensive list of x265 indicators
    x265_indicators = [
        'x265', 'h265', '265', 
        'hevc', 'nvenc', 'qsv', 'amf',
        'nvenc_h265', 'hevc_nvenc', 'qsv_h265', 'amf_h265',
        'hevc_qsv', 'hevc_amf', 'h.265', 'h265'
    ]
    
    # Check if any x265 indicator is present in the encoder name
    is_x265 = any(indicator in encoder_lower for indicator in x265_indicators)
    encoder = "x265" if is_x265 else "x264"
    logger.debug(f"Encoder type determined: {encoder} (from {encoder_name})")

    # Remove group tags like [Erai-raws] or [SubsPlease]
    base = re.sub(r'^\[[^\]]+\]\s*', '', filename)
    log_clean_step("Strip group tag", filename, base)

    # Remove file extensions
    base = os.path.splitext(base)[0]
    log_clean_step("Remove extension", filename, base)

    # Remove hash codes and random strings (typically 8-16 hex chars)
    original_base = base
    base = re.sub(r'\[?[0-9A-F]{8,16}\]?', '', base, flags=re.IGNORECASE)
    log_clean_step("Remove hash codes", original_base, base)

    # Remove resolution indicators if they're in brackets
    original_base = base
    base = re.sub(r'\[?\d{3,4}[pi]\]?', '', base, flags=re.IGNORECASE)
    log_clean_step("Remove resolution tags", original_base, base)

    # Remove common anime release tags but preserve REPACK if found earlier
    anime_tags = [
        'AMZN', 'WEB-DL', 'AVC', 'EAC3', 'MultiSub', 'DDP', 
        'AAC', 'x264', 'x265', 'HEVC', 'H264', 'H265', 'WEBRip',
        'WEB', 'DL', 'F3BA440E', 'Erai-raws', 'Erai.raws', 'HnY'
    ]
    
    original_base = base
    for tag in anime_tags:
        if repack_match and tag.lower() == 'repack':
            continue  # Skip if this is the repack tag we want to keep
        base = re.sub(rf'\[?{tag}\]?', '', base, flags=re.IGNORECASE)
    log_clean_step("Remove anime tags", original_base, base)

    # Remove remaining brackets and parentheses
    original_base = base
    base = re.sub(r'[\[\]()]', '', base)
    log_clean_step("Remove brackets", original_base, base)

    # Step 1: Truncate after season-episode pattern if found
    original_base = base
    base = truncate_after_season_episode(base)
    if original_base != base:
        log_clean_step("Truncate after SxxExx", original_base, base)

    # Handle episode numbers (support various formats)
    original_base = base
    # Case 1: Title - Episode (Yami Healer - 08)
    if re.search(r' - \d{1,3}(?!\d)', base):
        base = re.sub(r' - (\d{1,3})(?!\d)', r'.E\1', base)
        log_clean_step("Title - Episode format", original_base, base)
    # Case 2: Standard SXXEXX format
    elif re.search(r'S\d{1,2}E\d{1,3}', base, re.IGNORECASE):
        logger.debug("Standard SXXEXX format detected - no conversion needed")
    # Case 3: Title.Episode or Title Episode
    else:
        ep_match = re.search(r'(.+?[\.\s])(\d{1,3})(?!\d)', base)
        if ep_match and 1 <= len(ep_match.group(2)) <= 3:
            base = f"{ep_match.group(1)}E{ep_match.group(2).zfill(2)}"
            log_clean_step("Title.Episode format", original_base, base)

    # Remove any remaining special characters
    original_base = base
    base = re.sub(r'[^\w\s\.-]', ' ', base)
    log_clean_step("Remove special chars", original_base, base)

    # Normalize spaces and dots
    original_base = base
    base = re.sub(r'\s+', '.', base).strip('.')
    base = re.sub(r'\.{2,}', '.', base)
    log_clean_step("Normalize separators", original_base, base)

    # Detect audio and subtitle info if we have the full path
    audio_tag = ""
    sub_tag = ""
    
    if filepath:
        logger.debug(f"Analyzing audio/subtitle tracks in: {filepath}")
        audio_info = detect_audio_tracks(filepath)
        sub_info = detect_subtitles(filepath)

        # Build audio tag only if multilingual
        if audio_info['count'] > 1:
            if audio_info['languages']:
                langs = '+'.join(audio_info['languages'])
                audio_tag = f".{langs.upper()}"
                logger.debug(f"Found multi-language audio: {audio_tag}")
            else:
                audio_tag = ".MULTI.AUDIO"
                logger.debug("Found multiple audio tracks (unknown languages)")
        
        # Build subtitle tag only if English subs exist
        sub_tag = ".EN.SUB" if sub_info['has_eng'] else ""
        if sub_info['has_eng']:
            logger.debug("Found English subtitles")
        else:
            logger.debug("No English subtitles found")

    rename_part = (rename_pattern or "WEB-DL").upper()
    brand = branding_tag or "mRs"

    # Construct final filename
    if repack_tag and not re.search(r'\bREPACK\b', base, re.IGNORECASE):
        final_filename = f"{base}.{resolution}{audio_tag}{sub_tag}{repack_tag}.{rename_part}.{encoder}-{brand}.mkv"
        logger.debug("Adding REPACK tag to filename")
    else:
        final_filename = f"{base}.{resolution}{audio_tag}{sub_tag}.{rename_part}.{encoder}-{brand}.mkv"
    
    # Final cleanup of any accidental duplicates
    original_final = final_filename
    final_filename = re.sub(r'(repack\.)+', 'REPACK.', final_filename, flags=re.IGNORECASE)
    if original_final != final_filename:
        log_clean_step("Remove duplicate REPACK tags", original_final, final_filename)

    logger.info(f"Final cleaned filename: {final_filename}")
    return final_filename

def truncate_after_season_episode(filename):
    """
    Remove all information after season-episode patterns like S18E03 or S03.E074.
    Supports anime formats like EP01 or - 01.
    
    Args:
        filename: Input filename string
        
    Returns:
        Filename truncated after the first season-episode pattern found, or original if no pattern found
    """
    # Find the first season-episode pattern (case insensitive)
    # Supports formats: SXXEXX, SXX.EXXX, EPXX, or - XX
    original = filename
    match = re.search(r'(.*?(?:s\d{1,2}[\.-]?e\d{1,3}|ep\d{1,3}| - \d{1,3}))', filename, re.IGNORECASE)
    if match:
        result = match.group(1)
        logger.debug(f"Truncated after season-episode pattern: {original} -> {result}")
        return result
    
    logger.debug(f"No season-episode pattern found in: {filename}")
    return filename

def get_thumbnail_path(output_base, index, output_folder):
    """Generate thumbnail file path using the output filename pattern."""
    thumb_base = os.path.splitext(os.path.basename(output_base))[0]
    base = re.sub(r'^\[.*?\]\s*', '', base)  # [Group] prefix
    base = re.sub(r'^.*?-\s*', '', base)  # Group- prefix
    base = re.sub(r'^\s+', '', base)  # Clean leading spaces
    return os.path.join(output_folder, f"{thumb_base}_thumb_{index}.jpg")

def truncate_after_season_episode(filename):
    """
    Remove all information after season-episode patterns like S18E03 or S03.E074.
    
    Args:
        filename: Input filename string
        
    Returns:
        Filename truncated after the first season-episode pattern found, or original if no pattern found
    """
    # Find the first season-episode pattern (case insensitive)
    # Supports formats: SXXEXX or SXX.EXXX or EPXX
    original = filename
    match = re.search(r'(.*?(?:s\d{1,2}[\.-]?e\d{1,3}|ep\d{1,3})).*', filename, re.IGNORECASE)
    if match:
        result = match.group(1)
        logger.debug(f"Truncated after season-episode pattern: {original} -> {result}")
        return result
    
    logger.debug(f"No season-episode pattern found in: {filename}")
    return filename