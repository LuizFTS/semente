export namespace main {
	
	export class ManualRange {
	    start: string;
	    end: string;
	
	    static createFrom(source: any = {}) {
	        return new ManualRange(source);
	    }
	
	    constructor(source: any = {}) {
	        if ('string' === typeof source) source = JSON.parse(source);
	        this.start = source["start"];
	        this.end = source["end"];
	    }
	}
	export class AnalyzeRequest {
	    source: string;
	    output: string;
	    settings: Record<string, any>;
	    manual?: ManualRange;
	    range?: ManualRange;
	
	    static createFrom(source: any = {}) {
	        return new AnalyzeRequest(source);
	    }
	
	    constructor(source: any = {}) {
	        if ('string' === typeof source) source = JSON.parse(source);
	        this.source = source["source"];
	        this.output = source["output"];
	        this.settings = source["settings"];
	        this.manual = this.convertValues(source["manual"], ManualRange);
	        this.range = this.convertValues(source["range"], ManualRange);
	    }
	
		convertValues(a: any, classs: any, asMap: boolean = false): any {
		    if (!a) {
		        return a;
		    }
		    if (a.slice && a.map) {
		        return (a as any[]).map(elem => this.convertValues(elem, classs));
		    } else if ("object" === typeof a) {
		        if (asMap) {
		            for (const key of Object.keys(a)) {
		                a[key] = new classs(a[key]);
		            }
		            return a;
		        }
		        return new classs(a);
		    }
		    return a;
		}
	}
	export class AppInfo {
	    version: string;
	    projectRoot: string;
	    pythonPath: string;
	    encoder: string;
	    ffmpeg: boolean;
	    ready: boolean;
	
	    static createFrom(source: any = {}) {
	        return new AppInfo(source);
	    }
	
	    constructor(source: any = {}) {
	        if ('string' === typeof source) source = JSON.parse(source);
	        this.version = source["version"];
	        this.projectRoot = source["projectRoot"];
	        this.pythonPath = source["pythonPath"];
	        this.encoder = source["encoder"];
	        this.ffmpeg = source["ffmpeg"];
	        this.ready = source["ready"];
	    }
	}
	export class ClipPayload {
	    start: number;
	    end: number;
	    title: string;
	    reason: string;
	    score: number;
	    description: string;
	    hashtags: string[];
	
	    static createFrom(source: any = {}) {
	        return new ClipPayload(source);
	    }
	
	    constructor(source: any = {}) {
	        if ('string' === typeof source) source = JSON.parse(source);
	        this.start = source["start"];
	        this.end = source["end"];
	        this.title = source["title"];
	        this.reason = source["reason"];
	        this.score = source["score"];
	        this.description = source["description"];
	        this.hashtags = source["hashtags"];
	    }
	}
	
	export class RenderRequest {
	    clips: ClipPayload[];
	    output: string;
	    settings: Record<string, any>;
	
	    static createFrom(source: any = {}) {
	        return new RenderRequest(source);
	    }
	
	    constructor(source: any = {}) {
	        if ('string' === typeof source) source = JSON.parse(source);
	        this.clips = this.convertValues(source["clips"], ClipPayload);
	        this.output = source["output"];
	        this.settings = source["settings"];
	    }
	
		convertValues(a: any, classs: any, asMap: boolean = false): any {
		    if (!a) {
		        return a;
		    }
		    if (a.slice && a.map) {
		        return (a as any[]).map(elem => this.convertValues(elem, classs));
		    } else if ("object" === typeof a) {
		        if (asMap) {
		            for (const key of Object.keys(a)) {
		                a[key] = new classs(a[key]);
		            }
		            return a;
		        }
		        return new classs(a);
		    }
		    return a;
		}
	}
	export class TranscriptEdit {
	    index: number;
	    text: string;
	
	    static createFrom(source: any = {}) {
	        return new TranscriptEdit(source);
	    }
	
	    constructor(source: any = {}) {
	        if ('string' === typeof source) source = JSON.parse(source);
	        this.index = source["index"];
	        this.text = source["text"];
	    }
	}

}

