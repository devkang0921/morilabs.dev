<?php
$entries='';
for ($index=1;$index<=35;$index++) $entries.=$entry(sprintf('v%010d',$index),'제목 '.$index,date('c',strtotime('2026-01-01')+$index*86400));
$recent=shorts_recent_videos($feed($entries),strtotime('2026-12-01'));
check(count($recent)===30 && str_ends_with($recent[0]['youtubeUrl'],'v0000000035')
    && str_ends_with($recent[29]['youtubeUrl'],'v0000000006'),'30 latest feed records sorted and bounded');
$rows=[];
for ($index=1;$index<=35;$index++) $rows[]=['lockupViewModel'=>['contentId'=>sprintf('v%010d',$index),'contentType'=>'LOCKUP_CONTENT_TYPE_VIDEO']];
$rows[]=$rows[0]; $rows[]=['lockupViewModel'=>['contentId'=>'../escape']];
$playlist=['contents'=>['twoColumnBrowseResultsRenderer'=>['tabs'=>[['tabRenderer'=>['selected'=>true,'content'=>['sectionListRenderer'=>['contents'=>$rows]]]]]]],
    'sidebar'=>['lockupViewModel'=>['contentId'=>'foreign1234']]];
$playlistHtml='var ytInitialData = '.json_encode($playlist).';';
$ids=shorts_upload_video_ids($playlistHtml);
check(count($ids)===35 && $ids[0]==='v0000000001' && !in_array('foreign1234',$ids,true),'fixed upload page preserves ordered unique IDs, not recommendations');
foreach (['','bad','var ytInitialData = {};',str_repeat('x',5242881),'var ytInitialData = {bad};'] as $bad)
    check(shorts_upload_video_ids($bad)===[],'missing/malformed/oversized playlist safe fallback');
$watch=['videoDetails'=>['videoId'=>'abcdefghijk','channelId'=>SHORTS_YOUTUBE_CHANNEL,'title'=>'제목 <script>'],
    'microformat'=>['playerMicroformatRenderer'=>['publishDate'=>'2026-01-02T03:04:05+09:00']]];
$watchHtml=static fn($data)=>'var ytInitialPlayerResponse = '.json_encode($data).';';
check(shorts_watch_video($watchHtml($watch),'abcdefghijk',strtotime('2026-12-01'))['title']==='제목 <script>','public watch metadata is plain text');
foreach (['channelId'=>'other','videoId'=>'wrong000000','isUpcoming'=>true,'isLive'=>true,'title'=>''] as $key=>$value) {
    $bad=$watch; $bad['videoDetails'][$key]=$value;
    check(shorts_watch_video($watchHtml($bad),'abcdefghijk')===null,'watch rejects foreign/future/invalid metadata '.$key);
}
$fallback=['currentVideoEndpoint'=>['watchEndpoint'=>['videoId'=>'abcdefghijk']],
    'contents'=>['twoColumnWatchNextResults'=>['results'=>['results'=>['contents'=>[
        ['videoPrimaryInfoRenderer'=>['title'=>['runs'=>[['text'=>'공개 영상 제목']]],'dateText'=>['simpleText'=>'2026. 1. 2.']]],
        ['videoSecondaryInfoRenderer'=>['owner'=>['videoOwnerRenderer'=>['navigationEndpoint'=>['browseEndpoint'=>['browseId'=>SHORTS_YOUTUBE_CHANNEL]]]]]]
    ]]]]]];
$publicHtml='var ytInitialData = '.json_encode($fallback).';';
check(shorts_watch_video($publicHtml,'abcdefghijk',strtotime('2026-12-01'))['publishedAt']==='2026-01-02T00:00:00Z',
    'playback gate still allows verified publicly displayed calendar date');
check(shorts_watch_video($publicHtml,'other000000')===null,'public fallback bound to exact requested video');
$merged=shorts_merge_recent_videos($recent,array_slice($recent,0,4));
check(count($merged)===30 && $merged===$recent,'merge is deduplicated and descending, never fabricates fillers');
$videosEndpoint=preg_replace('/^require __DIR__ .*;$/m','',$sources['shorts-videos.php']);
foreach ([[false,'GET',[],401],[true,'POST',[],405],[true,'GET',['url'=>'http://127.0.0.1/'],400],[true,'GET',[],200]] as [$login,$method,$get,$status]) {
    $code=$sources['admin-auth.php'].substr($sources['_memory_fs.php'],5)
        .'function shorts_fetch_channel_videos(): array { return '.var_export($recent,true).'; }'
        .'$testLogin='.var_export($login,true).';$testExpired=false;'
        .'$_SERVER=["REQUEST_METHOD"=>'.var_export($method,true).'];$_GET='.var_export($get,true).';'
        .$memorySession.substr($videosEndpoint,5);
    [$exit,$out,$err]=subprocess($code);
    check($exit===0 && $err==='' && str_contains($out,'|STATUS='.$status)
        && ($status!==200 || count(json_decode(explode('|STATUS=',$out)[0],true)['items'])===30),'30-video endpoint authorization and actual projection');
}
